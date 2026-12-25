"""Exercise the real local decision journal with scripted edits and offline test output."""

import io
import json
import os
import unittest
from contextlib import redirect_stdout
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from encore_harness import joint, memory_index, memory_replay, unified, xml_example
from encore_harness.engine.core import digest, load, save

TEST = "tests/test_rewards.py"


def snapshot(key, target):
    # All three files define the same symbol. Only rewards.py has a matching test name.
    body = (
        f"def calculate_shipping(total):\n    if total > {key}:\n        return 0\n    return 4\n"
    ).encode()
    test = (
        f"from {target} import calculate_shipping as fee\n"
        "def calculate_shipping(total):\n    return 5\n"
        "def test_fee():\n    assert fee(0) == calculate_shipping(0)\n"
        "def test_control():\n    assert fee(10) >= 0\n"
    )
    return {"pricing.py": body, "rewards.py": body, TEST: test.encode()}


def check(files, paths):
    # Only replace the Docker boundary. RepositoryCheck still runs both baseline and
    # patched checks twice, with a regression control and no worker-authored tests.
    if paths not in ([TEST], [xml_example.ORIGINAL]):
        raise AssertionError(paths)
    name = files[paths[0]].decode().split()[1] + ".py"
    red = b"return 4" in files[name]
    return dict(
        rc=int(red), cases={"fee": "failed" if red else "pass", "control": "pass"}, errors=[]
    )


class GlobalNavigation(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": "offline"}))
        self.enterContext(patch("http.client.HTTPSConnection", side_effect=AssertionError))
        self.enterContext(patch.object(unified.JobMeter, "ask", side_effect=AssertionError))
        self.enterContext(patch.object(unified, "ROOT", self.root))
        self.enterContext(patch.object(unified, "work", side_effect=self.worker))
        self.enterContext(
            patch.object(unified, "schedule", return_value=("observe", dict(reason="no_cues")))
        )
        self.enterContext(
            patch.object(joint, "RepositoryCheck", partial(joint.RepositoryCheck, check=check))
        )
        self.clock = 100
        self.responded = True
        self.replacement = "return 5"

    def worker(self, label, policy, actions, *, meta, navigator, out, **kwargs):
        self.assertEqual(label, "main")
        self.clock += 1
        navigator.start()
        files = navigator.files
        test = TEST if TEST in files else xml_example.ORIGINAL
        name = files[test].decode().split()[1] + ".py"
        trace = dict(
            started=self.clock,
            policy=policy,
            task=meta,
            status="Submitted",
            changes={name: files[name].decode().replace("return 4", self.replacement)},
            experience=dict(hits=[]),
            receipts=[],
            events=[dict(cmd="edit", text="private worker output", rc=0)],
            notes=[],
            navigation=dict(
                initial=navigator.initial_ranking(self.responded),
                actions=navigator.log,
                weights=navigator.rules,
            ),
        )
        save(out / label / "trace.json", trace)
        return trace

    def submit(
        self, key, *, repo=None, target="rewards", task=None, xml=False, tree=None, base=None
    ):
        project = key if repo is None else repo
        task = task or f"Repair calculate_shipping in store {key}. Run {TEST}."
        opts = dict(
            github_url=f"https://github.com/team{project}/shipping-{project}",
            expected_commit=digest(key if base is None else base)[:40],
            from_archive=True,
        )
        files = snapshot(key if tree is None else tree, target)
        if xml:
            task = xml_example.TASK
            opts.update(
                github_url="https://github.com/martinblech/xmltodict",
                expected_commit=xml_example.BASE,
                bundled=True,
                initial_votes=memory_replay.development_votes(),
                verify=lambda *_: dict(passed=True, summary="offline"),
            )
            files = {
                name.replace("rewards", "xmltodict"): body.replace(
                    b"rewards", b"xmltodict"
                ).replace(b"calculate_shipping", b"parse")
                for name, body in files.items()
            }
        with (
            patch.object(unified.github_archive, "read", return_value=files),
            redirect_stdout(io.StringIO()) as output,
        ):
            unified.main(["--repo", str(self.root), "--task", task, "--live"], **opts)
        result = json.loads(output.getvalue())
        path = Path(result["audit"]).parent
        first = load(path / "main" / "trace.json")["navigation"]["actions"][0]["path"]
        return result, first

    def read(self):
        view = memory_index.index(self.root, include_global=True)
        self.assertEqual(view["skipped"], 0)
        self.assertFalse(view["truncated"])
        serialized = json.dumps(view["global_memory"])
        for value in ("private worker output", "calculate_shipping", "pricing.py", "rewards.py"):
            self.assertNotIn(value, serialized)
        return view

    def rule(self):
        (rule,) = [
            row
            for row in self.read()["global_memory"]["rules"]
            if row["origin"] == "live" and row["rule"] == "test_peer"
        ]
        return rule

    def activate(self):
        for i in (1, 2):
            result, first = self.submit(i)
            self.assertEqual(first, "pricing.py")
            self.assertEqual(result["navigation_feedback"], "recorded")
        candidate = self.rule()
        self.assertEqual(candidate["stage"], "candidate")
        self.assertEqual(len(candidate["sources"]), 2)
        self.assertEqual([v["net"] for v in candidate["source_votes"]], [1, 1])
        self.assertIn("test_peer", self.read()["streams"][0]["runs"][0]["clues"]["helped"])
        self.assertEqual(candidate["validation"], [])

        for index in range(3, 14):
            result, first = self.submit(index)
            self.assertEqual(first, "pricing.py")
            self.assertEqual(result["insights"]["before"]["navigation"], 0)
            rule = self.rule()
            self.assertEqual(rule["version"], candidate["version"])
            self.assertEqual(rule["uses"], 0)
            self.assertEqual(rule["wins"], index - 2)
            self.assertEqual(rule["stage"], "active" if index == 13 else "candidate")
        self.assertEqual(rule["wins"], 11)
        self.assertEqual(rule["stage"], "active")
        self.assertGreaterEqual(rule["evidence"], rule["required"])
        self.assertGreater(len(rule["validation"]), 1)
        self.assertTrue(set(rule["sources"]).isdisjoint(v["repo"] for v in rule["validation"]))
        run = self.read()["streams"][0]["runs"][0]
        self.assertEqual(run["transfer"]["status"], "shadow")
        self.assertEqual(run["transfer"]["outcome"], "win")

    def test_frozen_rule_is_scored_before_delivery_and_suspended_after_a_loss(self):
        self.activate()
        result, first = self.submit(40)
        self.assertEqual(first, "rewards.py")
        self.assertEqual(result["insights"]["before"]["navigation"], 0)
        self.assertEqual(result["insights"]["memory"]["eligible_votes"], 0)
        self.assertTrue(result["insights"]["memory"]["first_changed"])
        used = self.read()["streams"][0]["runs"][0]["transfer"]
        self.assertEqual(used["status"], "applied")
        self.assertTrue(used["delivery"])
        self.assertEqual(self.rule()["uses"], 1)
        self.assertEqual(self.rule()["wins"], 11)

        _, first = self.submit(41, target="pricing")
        self.assertEqual(first, "rewards.py")
        self.assertEqual(self.rule()["stage"], "suspended")
        self.assertEqual(self.rule()["pause"], {"repo": "team41/shipping-41", "cause": "loss"})
        self.assertEqual(self.read()["streams"][0]["runs"][0]["transfer"]["outcome"], "loss")
        self.assertEqual(self.submit(42)[1], "pricing.py")

    def test_undelivered_attempt_cannot_claim_use_and_a_failing_patch_suspends(self):
        self.activate()
        self.responded = False
        self.replacement = "return 4 + 0"
        self.submit(40)
        unused = self.read()["streams"][0]["runs"][0]["transfer"]
        self.assertFalse(unused["delivery"])
        self.assertIsNone(unused["outcome"])
        self.assertEqual(self.rule()["uses"], 0)
        self.assertEqual(self.rule()["stage"], "active")

        self.responded = True
        self.replacement = "return 4 + 0"
        result, first = self.submit(41)
        self.assertEqual(first, "rewards.py")
        self.assertEqual(result["navigation_feedback"], "unverified")
        self.assertEqual(result["navigation_signal"], "still_failing")
        self.assertEqual(self.rule()["stage"], "suspended")
        self.assertEqual(self.rule()["pause"]["cause"], "still_failing")
        self.assertEqual(self.rule()["wins"], 11)
        self.assertEqual(self.submit(42)[1], "pricing.py")

    def test_truncated_or_modified_journal_disables_cross_project_delivery(self):
        self.activate()
        with patch.object(memory_index, "MAX_STREAMS", 2):
            self.assertFalse(memory_index.catalog(self.root).available)
            result, first = self.submit(40)
            self.assertEqual(first, "pricing.py")
            self.assertEqual(load(result["audit"])["global_ranking"]["status"], "unavailable")
        self.assertEqual(self.rule()["stage"], "active")
        result, _ = self.submit(41)
        decision = load(result["audit"])
        self.assertEqual(decision["global_ranking"]["status"], "applied")
        decision["global_ranking"]["delivery"] = False
        save(result["audit"], decision)
        self.assertFalse(memory_index.catalog(self.root).available)
        result, first = self.submit(42)
        self.assertEqual(first, "pricing.py")
        self.assertEqual(load(result["audit"])["global_ranking"]["status"], "unavailable")

    def test_unverified_or_unavailable_checks_cannot_teach_or_validate(self):
        self.submit(1)
        self.replacement = "return 4 + 0"
        result, _ = self.submit(2)
        self.assertEqual(result["navigation_signal"], "still_failing")
        self.assertEqual(len(self.rule()["sources"]), 1)
        self.replacement = "return 5"
        self.submit(3)
        before = self.rule()
        self.assertEqual(len(before["sources"]), 2)
        with patch.object(joint, "RepositoryCheck", side_effect=OSError("offline")):
            result, _ = self.submit(4)
        self.assertEqual(result["navigation_signal"], "unavailable")
        self.assertEqual(self.rule(), before)
        self.assertIsNone(self.read()["streams"][0]["runs"][0]["transfer"]["outcome"])

    def test_no_cross_project_credit_for_retry_or_preloaded_example(self):
        self.submit(1)
        self.submit(2)
        before = self.rule()
        example, _ = self.submit(3, xml=True)
        self.assertEqual(example["navigation_feedback"], "recorded")
        self.assertEqual(example["insights"]["before"]["navigation"], 8)
        self.assertEqual(self.rule(), before)
        self.submit(4, task=f"Repair calculate_shipping in store 1. Run {TEST}.")
        self.assertEqual(self.rule(), before)
        self.submit(5, repo=1)
        self.assertEqual(self.rule()["validation"], [])
        self.submit(6)
        checked = self.rule()
        self.assertEqual(checked["wins"], 1)
        self.assertEqual(checked["stage"], "candidate")
        self.submit(7, repo=6)
        self.assertEqual(self.rule()["wins"], 1)
        for key, options in ((8, {"tree": 1}), (9, {"base": 6})):
            result, _ = self.submit(key, **options)
            self.assertEqual(load(result["audit"])["global_ranking"]["status"], "ineligible")
            self.assertEqual(self.rule()["wins"], 1)
