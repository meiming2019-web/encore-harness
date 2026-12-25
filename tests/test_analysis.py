"""Exercise the read-only snapshot path without a provider, checkout or container."""

import json
import unittest
from unittest.mock import Mock, patch

from encore_harness import activity, analysis
from encore_harness.engine.core import encode


def _meter(answer="The caller lowercases the value.", sources=(1,)):
    meter = Mock()
    meter.ask.return_value = (dict(content=encode(dict(answer=answer, sources=sources))), {})
    return meter


def _request(meter):
    meter.ask.assert_called_once()
    (scope, messages), kwargs = meter.ask.call_args
    assert scope == "analysis/test"
    assert kwargs == {"limit": 800}
    assert [m["role"] for m in messages] == ["system", "user"]
    assert "untrusted" in messages[0]["content"]
    assert len(encode(messages).encode()) <= 14_500
    return json.loads(messages[1]["content"])


class TestAnalysis(unittest.TestCase):
    def test_cite_selected_lines_only_and_read_each_file_once(self):
        files = {
            "pkg/units.py": b"# Header\n" * 30
            + b"def lower_text(value):\n    return value.lower()\n",
            "app.py": b"from pkg.units import lower_text\nprint(lower_text('A'))",
        }
        original = files.copy()
        meter = _meter(sources=[2, 1, 2])
        events = []
        with (
            activity.listen(events.append, demo=True),
            patch("subprocess.run", side_effect=AssertionError("No shell access")),
        ):
            result = analysis.analyze(files, "Explain lower_text()", meter, "analysis/test")
        self.assertEqual(files, original)
        payload = _request(meter)
        self.assertEqual(payload["question"], "Explain lower_text()")
        rows = payload["excerpts"]
        self.assertEqual(rows[0]["path"], "pkg/units.py")
        self.assertIn("31: def lower_text(value):", rows[0]["text"])
        self.assertIn("32:     return value.lower()", rows[0]["text"])
        self.assertEqual(rows[1]["path"], "app.py")
        self.assertEqual(
            result,
            dict(
                answer="The caller lowercases the value.",
                sources=[
                    dict(path="app.py", start=1, end=2),
                    dict(path="pkg/units.py", start=27, end=32),
                ],
            ),
        )
        self.assertEqual([event["kind"] for event in events], ["read", "read", "model"])
        self.assertTrue(all(event["actor"] == "agent" for event in events))
        self.assertNotIn("lower_text", encode(events))

    def test_overview_in_question_language_uses_readme_and_entry_point(self):
        files = {
            "aaaa.py": b"raise AssertionError('Never import this module')",
            "pkg/__main__.py": b"from .cli import run\nrun()",
            "README.rst": b"Formatter\n=========",
            "pkg/cli.py": b"def run():\n    print('hello')",
        }
        question = "\u8fd9\u4e2a\u9879\u76ee\u662f\u505a\u4ec0\u4e48\u7684\uff1f"
        answer = "\u8fd9\u662f\u4e00\u4e2a\u683c\u5f0f\u5316\u5de5\u5177\u3002"
        meter = _meter(answer=answer, sources=[1, 2])
        result = analysis.analyze(files, question, meter, "analysis/test")
        self.assertEqual(result["answer"], answer)
        self.assertEqual(
            [item["path"] for item in result["sources"]], ["README.rst", "pkg/__main__.py"]
        )
        self.assertEqual(_request(meter)["question"], question)

    def test_identifier_touching_non_ascii_prose_limits_scope(self):
        files = {
            "pkg/parser.py": b"def parse_value(text):\n    return int(text)\n",
            "main.py": b"unrelated = True",
            "README.md": b"Unrelated project background.",
        }
        question = "\u8bf7\u89e3\u91caparse_value\u7684\u4f5c\u7528"
        meter = _meter()
        analysis.analyze(files, question, meter, "analysis/test")
        payload = _request(meter)
        self.assertEqual(payload["question"], question)
        self.assertEqual([x["path"] for x in payload["excerpts"]], ["pkg/parser.py"])

    def test_no_unsafe_filenames_binary_or_credential_content_reaches_model(self):
        files = {
            name: b"DO_NOT_SEND = 1"
            for name in (
                "/tmp/readme.py",
                "../other.py",
                ".hidden/x.py",
                "not code.py",
                "config.py",
                "tokens.py",
                "secrets/key.py",
                "tests/sample.py",
                "README.png",
                "README.md.py!",
            )
        }
        files.update(
            {
                "binary.py": b"DO_NOT_SEND\x00",
                "unknown.py": b"DO_NOT_SEND\xff",
                "README.md": b"DO_NOT_SEND\n" + b"more\n" * 40 + b"password = 'abc'",
                "lib/util.py": b"DO_NOT_SEND\napi_key = 'dummy'",
                "main.py": b"print('safe example')",
            }
        )
        meter = _meter()
        analysis.analyze(files, "What does this do?", meter, "analysis/test")
        payload = _request(meter)
        self.assertNotIn("DO_NOT_SEND", encode(payload))
        self.assertEqual([x["path"] for x in payload["excerpts"]], ["main.py"])

    def test_locates_real_identifiers_beyond_the_initial_window_in_other_languages(self):
        for name, line in (
            ("format.js", "export function formatAmount(cents) { return cents / 100; }"),
            ("format.ts", "function formatAmount(cents: number) { return cents / 100; }"),
            ("format.go", "func formatAmount(v int) int { return v / 100 }"),
            ("Format.java", "static int formatAmount(int v) { return v / 100; }"),
            ("format.rs", "pub fn formatAmount(v: i32) -> i32 { v / 100 }"),
        ):
            with self.subTest(path=name):
                path = "src/" + name
                files = {
                    path: b"// header\n" * 60 + line.encode(),
                    "README.md": b"Unrelated overview",
                    "main.py": b"print(0)",
                }
                meter = _meter()
                analysis.analyze(files, "Explain formatAmount()", meter, "analysis/test")
                excerpts = _request(meter)["excerpts"]
                self.assertEqual([x["path"] for x in excerpts], [path])
                self.assertIn("61: " + line, excerpts[0]["text"])

    def test_named_path_excludes_same_stem_in_another_language(self):
        files = {
            "src/main.ts": b"export const id = 1;",
            "src/main.py": b"def main():\n    return 2",
            "README.md": b"See src/main.ts",
        }
        meter = _meter()
        analysis.analyze(files, "Explain src/main.ts.", meter, "analysis/test")
        self.assertEqual([x["path"] for x in _request(meter)["excerpts"]], ["src/main.ts"])

    def test_explicit_document_path_and_line_limit_the_scope(self):
        files = {
            "docs/start.md": b"intro\n" * 80 + b"Install instructions\n",
            "README.md": b"Overview",
            "main.js": b"run()",
        }
        meter = _meter()
        analysis.analyze(files, "Explain docs/start.md:81", meter, "analysis/test")
        excerpts = _request(meter)["excerpts"]
        self.assertEqual([x["path"] for x in excerpts], ["docs/start.md"])
        self.assertIn("81: Install instructions", excerpts[0]["text"])

    def test_limits_include_escaped_json_and_multibyte_lines(self):
        data = ('\u754c"\\' * 300 + "\n").encode() * 50
        files = {f"pkg/mod{i}.py": data for i in range(25)}
        meter = _meter()
        analysis.analyze(files, "Describe this package.", meter, "analysis/test")
        rows = _request(meter)["excerpts"]
        self.assertTrue(rows)
        for i, row in enumerate(rows, 1):
            self.assertEqual(row["id"], i)
            self.assertEqual(len(row["text"].splitlines()), row["end"] - row["start"] + 1)

    def test_invalid_response_never_retried_or_used_for_paths(self):
        for raw in [
            None,
            "not JSON",
            "[]",
            "{}",
            '{"answer": "a", "sources": [1], "command":"edit"}',
            *(
                encode(dict(answer="ok", sources=value))
                for value in (
                    None,
                    "1",
                    [],
                    [0],
                    [2],
                    [-1],
                    [True],
                    [1.0],
                    ["main.py"],
                    [{"path": "/home/x"}],
                )
            ),
            *(
                encode(dict(answer=value, sources=[1]))
                for value in (
                    None,
                    "",
                    "  ",
                    ["ok"],
                    "```python\npass\n```",
                    "password = 'abc'",
                    "x" * 3201,
                )
            ),
        ]:
            with self.subTest(raw=repr(raw)[:70]):
                meter = Mock()
                meter.ask.return_value = (dict(content=raw), {})
                with self.assertRaisesRegex(ValueError, "valid source references"):
                    analysis.analyze({"main.py": b"pass"}, "Explain it.", meter, "analysis/test")
                meter.ask.assert_called_once()

    def test_unsafe_request_or_no_evidence_does_not_bill(self):
        for files, task in [
            ({}, "What does it do?"),
            ({"secret.py": b"x=1"}, "Explain it."),
            ({"main.py": b"pass"}, "password = 'abc'"),
            ({"main.py": b"pass"}, " "),
        ]:
            meter = _meter()
            with self.assertRaises(ValueError):
                analysis.analyze(files, task, meter, "analysis/test")
            meter.ask.assert_not_called()

    def test_payment_failure_propagates_without_retry(self):
        meter = Mock()
        meter.ask.side_effect = RuntimeError("Spend ceiling reached")
        with self.assertRaisesRegex(RuntimeError, "Spend ceiling reached"):
            analysis.analyze({"main.py": b"pass"}, "Explain it.", meter, "analysis/test")
        meter.ask.assert_called_once()
