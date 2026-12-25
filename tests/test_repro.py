"""Regression and policy-admission tests. No provider or Docker required."""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from encore_harness import recover_cli
from encore_harness.checked_cli import reproduction_result
from encore_harness.engine.core import Meter, digest, load
from encore_harness.repro import Reproduction, repaired, resolve
from encore_harness.stop_release import FULL, SUITE, audit, package, released

RED = dict(rc=1, cases={"a": "failed", "b": "pass"}, errors=[], details=[])
GREEN = dict(rc=0, cases={"a": "pass", "b": "pass"}, errors=[], details=[])
TREE = {"src/a.py": b"x=1", "tests/test_a.py": b"original"}
DIFF = {"src/a.py": "x=2"}
NAME = "test_a.py"


class ReproTests(unittest.TestCase):
    def test_red_must_be_stable_and_not_a_collection_error(self):
        for result in (
            GREEN,
            dict(RED, errors=["collection"]),
            dict(RED, details=["NameError: missing"]),
            dict(RED, rc=2),
        ):
            gate = Reproduction("a", TREE, NAME, b"test", check=Mock(return_value=result))
            self.assertFalse(gate.ready)
            self.assertEqual("unknown", gate.evaluate(DIFF)["signal"])
        gate = Reproduction("a", TREE, NAME, b"t", check=Mock(side_effect=[RED, GREEN]))
        self.assertFalse(gate.ready)

    def test_reproduction_is_private_and_checks_read_originals(self):
        calls = Mock(side_effect=[RED, RED, GREEN, GREEN, GREEN, GREEN])
        before = copy.deepcopy(TREE)
        case = Reproduction("a", TREE, NAME, b"watch", check=calls)
        for _ in range(2):
            self.assertEqual(case.evaluate(DIFF)["signal"], "reproduced_and_fixed")
        self.assertEqual(calls.call_count, 6)
        self.assertEqual(
            [x.args[0]["tests/test_a.py"] for x in calls.call_args_list],
            [b"watch", b"watch", b"watch", b"original", b"original", b"watch"],
        )
        self.assertEqual(before, TREE)
        with self.assertRaises(ValueError):
            case.evaluate({"tests/test_a.py": "discard"})

    def test_skips_regressions_and_flakes_never_approve(self):
        self.assertFalse(repaired(RED, dict(GREEN, cases={"a": "skip", "b": "pass"})))
        self.assertFalse(repaired(RED, dict(GREEN, cases={"a": "pass"})))
        for sequence, signal in [
            ([RED], "still_failing"),
            ([GREEN, GREEN, RED], "regression"),
            ([GREEN, GREEN, GREEN, RED], "unstable"),
        ]:
            c = Reproduction(
                "a", TREE, NAME, b"check", check=Mock(side_effect=[RED, RED, *sequence])
            )
            self.assertEqual(signal, c.evaluate(DIFF)["signal"])

    def test_require_clean_regression_and_matching_path(self):
        c = Reproduction(
            "a", {"src/a.py": b"x=1"}, NAME, b"new", check=Mock(side_effect=[RED, RED, GREEN])
        )
        self.assertEqual(c.evaluate(DIFF)["signal"], "missing_regression")
        ambiguous = {**TREE, "another/test_a.py": b""}
        self.assertEqual(resolve("Check tests/test_a.py", ambiguous, NAME), "tests/test_a.py")
        for bad in ("../test_a.py", "/tmp/test_a.py", "setup.py", "conftest.py", NAME):
            with self.assertRaises(ValueError):
                resolve("x", ambiguous, bad)

    def test_external_fixture_cli_preview_is_free(self):
        with tempfile.TemporaryDirectory() as folder:
            module = Path(folder) / NAME
            module.write_text("def test_a(): assert False")
            output = io.StringIO()
            with (
                patch.object(recover_cli, "committed", return_value=("abc", TREE)),
                contextlib.redirect_stdout(output),
            ):
                recover_cli.main(
                    ["--variant", "checked", "--task", "change it", "--repro-file", str(module)]
                )
            info = json.loads(output.getvalue())
            self.assertEqual(info["paid_requests"], 0)
            self.assertEqual(info["reproduction_module"], "tests/test_a.py")
            self.assertNotIn("assert False", str(info))

    def test_reject_unvalidated_live_policy_and_ambiguous_probe(self):
        with contextlib.redirect_stderr(io.StringIO()):
            for args in (
                ["--examples", "examples.json"],
                ["--check-behavior", "--repro-file", "x"],
            ):
                with self.assertRaises(SystemExit):
                    recover_cli.main(["--variant", "checked", "--live", "--task", "a", *args])

    def test_wrong_patch_or_fixture_cannot_inherit_credit(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            meter = Meter(0.5, root=out)
            h = digest(DIFF)
            t = dict(
                evidence=dict(
                    ready=True,
                    source="1",
                    path=NAME,
                    results={h: dict(signal="reproduced_and_fixed")},
                ),
                selection=dict(why="reproduction", patch=h, fixture="1"),
                selected=DIFF,
                status="StoppedForReview",
                receipts=[{}],
            )
            for field in ("correct", "wrong", "different"):
                record = copy.deepcopy(t)
                if field == "wrong":
                    record["selected"] = {"a.py": "bad"}
                if field == "different":
                    record["selection"]["fixture"] = "other"
                ans = reproduction_result(record, released(), meter, out)
                self.assertEqual(ans["reproduction_passed"], field == "correct")
                self.assertIsNone(ans["verified_independently"])
                self.assertTrue(ans["review_required"])


class DeploymentTests(unittest.TestCase):
    def test_validation_cannot_tune_the_candidate(self):
        items = load(Path(__file__).with_name("fixtures") / "stopping.json")
        examples, rows = items["development"], items["validation"]
        primary = audit(examples, rows)
        self.assertEqual(primary["candidate_gate"]["losses"], 2)
        mutated = copy.deepcopy(rows)
        for r in mutated:
            for v in r["verdicts"].values():
                v["ok"] = False
        self.assertEqual(audit(examples, mutated)["candidate"], primary["candidate"])
        for key in ("task", "base", "trace", "repo"):
            bad = copy.deepcopy(rows)
            bad[0][key] = examples[0][key]
            with self.assertRaises(ValueError):
                audit(examples, bad)

    def test_release_falls_back_when_transfer_fails(self):
        manifest = released()
        self.assertEqual(manifest["policy"], FULL)
        self.assertTrue(manifest["reproduction"])
        a = copy.deepcopy(manifest["audit"])
        a["archive_gate"] = {"eligible": True}
        self.assertEqual(package(a)["policy"], SUITE)
        a["repro_live"] = {"eligible": False}
        self.assertFalse(package(a)["reproduction"])
