"""Repository-only localization never imports candidate code or reads the host tree."""

import unittest

from encore_harness.locator import locate


class TestLocator(unittest.TestCase):
    def test_latest_production_frame_wins_and_exclusion_moves_to_new_window(self):
        files = {
            "lib/common.py": b"def slug_text(s):\n    return s.lower()\n",
            "lib/reader.py": b"from lib.common import slug_text\nprint(slug_text('X'))",
            "tests/demo.py": b"assert False",
        }
        stack = (
            'File "/job/lib/reader.py", line 2, in render\n'
            'File "/job/lib/common.py", line 2, in slug_text\n'
            'File "/job/tests/demo.py", line 1, in test_case'
        )
        rows = locate(files, "slug_text() fails", evidence=stack)
        self.assertEqual(
            [(r["path"], r["line"]) for r in rows], [("lib/common.py", 2), ("lib/reader.py", 2)]
        )
        self.assertEqual(rows[0]["reason"], "traceback")
        self.assertIn("2:     return s.lower()", rows[0]["text"])
        self.assertEqual(
            locate(files, "slug_text() fails", evidence=stack, exclude=[("lib/common.py", 1)]),
            rows[1:],
        )

    def test_symbol_definition_and_its_caller_are_distinct(self):
        files = {
            "consumer.py": b"def convert(data):\n    return parse_unit(data)",
            "lib/units.py": b"class Units:\n    async def parse_unit(self, value):\n        pass",
            "lib/similar.py": b"def parse_unit_longer(): pass",
        }
        original = files.copy()
        rows = locate(files, "Fix parse_unit()")
        self.assertEqual([r["reason"] for r in rows], ["definition", "reference"])
        self.assertEqual(rows[0]["line"], 2)
        self.assertEqual(rows, locate(dict(reversed(list(files.items()))), "Fix parse_unit()"))
        self.assertEqual(rows[:1], locate(files, "Fix parse_unit()", limit=1))
        self.assertEqual(files, original)

    def test_unique_name_and_traceback_line(self):
        files = {"lib/data.py": b"# note\nclass Model:\n    pass"}
        self.assertEqual(locate(files, "Inspect data.py")[0]["reason"], "path")
        self.assertEqual(locate(files, "./lib/data.py:3")[0]["line"], 3)
        self.assertEqual(locate(files, "./lib/data.py:4"), [])
        self.assertEqual(locate(files, "./lib/data.py:0"), [])
        files["another/data.py"] = files["lib/data.py"]
        self.assertEqual(locate(files, "data.py:2"), [])
        self.assertEqual(
            locate(files, "Please fix lib/data.py:2"),
            [
                dict(
                    path="lib/data.py",
                    line=2,
                    reason="traceback",
                    text="1: # note\n2: class Model:\n3:     pass",
                )
            ],
        )

    def test_rare_words_no_signal_or_irrelevant_paths(self):
        files = {
            "a.py": b"raise RuntimeError('unexpected checksum')",
            "b.py": b"print('unexpected')",
        }
        self.assertEqual(locate(files, "unexpected checksum")[0]["path"], "a.py")
        self.assertEqual(locate(files, "unexpected"), [])
        self.assertEqual(locate(files, "please fix this bug"), [])
        self.assertEqual(locate(files, "checksum", limit=0), [])
        bad = {
            path: b"def call_me(): raise AssertionError()"
            for path in (
                "tests/mock.py",
                "lib/test_foo.py",
                "x_test.py",
                "setup.py",
                "docs/demo.py",
                "/tmp/abs.py",
                "../out.py",
                "vendor/x.py",
                "*.py",
                "x;rm.py",
                "x.sh",
                ".git/x.py",
            )
        }
        bad["binary.py"] = b"call_me\0"
        self.assertEqual(locate(bad, "call_me()"), [])

    def test_short_nonoverlapping_windows_keep_anchor(self):
        file = b"\n".join([b"x = '" + b"x" * 1200 + b"'" for _ in range(20)])
        rows = locate({"large.py": file}, "large.py:2 large.py:10 large.py:11")
        self.assertEqual([r["line"] for r in rows], [11, 2])
        for row in rows:
            self.assertLessEqual(len(row["text"]), 700)
            self.assertIn(f"{row['line']}: ", row["text"])
