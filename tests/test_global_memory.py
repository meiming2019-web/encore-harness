"""Boundary tests for local and shared file-selection memory."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from encore_harness import global_memory as gm
from encore_harness import memory_index, navigation, repository
from encore_harness.engine.core import digest


def choices(memory=None):
    files = {"a.py": b"def compute(x): return x", "b.py": b"def compute(x): return x"}
    nav = navigation.Navigator(
        files, "Fix compute() in tests/test_b.py", memory or {}, general=True
    )
    return nav


class Scope(unittest.TestCase):
    def test_checkout_aliases_never_multiply_independent_projects(self):
        project = gm.project("https://github.com/org/sample")
        for url in (
            "https://github.com/Org/Sample.git/",
            "git@github.com:org/sample.git",
            "ssh://git@github.com/ORG/Sample",
        ):
            with patch.object(repository, "_git", return_value=url.encode()) as call:
                self.assertEqual(gm.checkout_project("repo"), project)
                self.assertIn("--no-includes", call.call_args.args)
        for invalid in (b"file:///temp/local", b"https://token@github.com/org/sample", b""):
            with patch.object(repository, "_git", return_value=invalid):
                self.assertIsNone(gm.checkout_project("repo"))
        with patch.object(repository, "_git", side_effect=OSError):
            self.assertIsNone(gm.checkout_project("repo"))

    def test_local_and_explicit_evidence_take_precedence_over_approved_rules(self):
        book = gm.Book()
        rule = book.rules["test_peer"]
        for repo in ("negative", "source1", "source2"):
            rule.discover(repo, -1 if repo == "negative" else 1)
        self.assertEqual(set(rule.sources), {"source1", "source2", "negative"})
        rule.checks = {n: "win" for n in range(11)}
        self.assertEqual(rule.stage, "active")
        nav = choices()
        self.assertEqual(book.prepare("new", "base", nav)["status"], "applied")
        self.assertEqual(nav.queue[0]["path"], "b.py")
        self.assertEqual(book.prepare("negative", "base", choices())["status"], "unchanged")
        local = choices({digest("other"): {"helped": ["named"], "missed": []}})
        self.assertEqual(book.prepare("new", "base", local)["status"], "local")
        self.assertIsNone(local.global_rule)
        for path, reason in (("a.py", "traceback"), ("a.js", "definition")):
            nav = choices()
            nav.rows[0].update(path=path, reason=reason)
            self.assertEqual(book.prepare("new", "base", nav)["status"], "unchanged")
            self.assertIsNone(nav.global_rule)

    def test_one_source_and_many_ties_cannot_authorize_a_candidate(self):
        rule = gm.Rule("module")
        for _ in range(60):
            rule.discover("one", 1)
        self.assertFalse(rule.sources)
        rule.discover("another", 1)
        version = rule.key
        rule.discover("independent", 1)
        self.assertEqual(rule.key, version)
        rule.checks = {i: "tie" for i in range(40)}
        rule.checks.update({i: "win" for i in range(10)})
        self.assertEqual(rule.stage, "candidate")
        rule.checks[10] = "loss"
        self.assertLess(gm.evidence(10, 1), gm.evidence(10, 0))
        self.assertEqual(rule.stage, "candidate")
        self.assertEqual(gm.evidence(3, 3), 0)
        self.assertEqual(gm.evidence(2, 3), 0)

    def test_historical_panels_never_enter_the_live_catalog(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            shared = memory_index.index(root, include_global=True)["global_memory"]
            self.assertEqual(shared["rules"], [])
            self.assertEqual(
                [(r["baseline_hits"], r["learned_hits"]) for r in shared["reports"]],
                [(80, 90), (27, 26)],
            )
            study = shared["study"]
            self.assertEqual((study["tasks"], study["projects"]), (253, 33))
            for row in study["rules"] + shared["reports"]:
                self.assertEqual((row["stage"], row["origin"]), ("audit", "historical"))
                self.assertFalse(set(row["sources"]) & {v["repo"] for v in row["validation"]})
                for field in ("wins", "losses", "ties"):
                    self.assertEqual(row[field], sum(v[field] for v in row["validation"]))
            self.assertTrue(all(r["evidence"] < r["required"] for r in study["rules"]))
            with patch.object(memory_index, "_audits", side_effect=ValueError) as archive:
                self.assertEqual(memory_index.catalog(root).summary()["rules"], [])
                archive.assert_not_called()
                shared = memory_index.index(root, include_global=True)["global_memory"]
                self.assertTrue(shared["available"])
                self.assertTrue(shared["audit_unavailable"])
                self.assertEqual(shared["rules"], [])
            self.assertEqual(list(root.iterdir()), [])

    def test_linked_stream_disables_sharing(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            streams = root / "unified" / "streams"
            streams.mkdir(parents=True)
            (streams / ("0" * 64)).symlink_to(root, target_is_directory=True)
            self.assertFalse(memory_index.catalog(root).available)
