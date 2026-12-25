"""Exercise GitHub selection, revision pinning and read-only questions offline."""

import json
import os
import shutil
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from encore_harness import demo, repository, unified, web
from encore_harness.engine.core import Meter
from encore_harness.engine.sandbox import unpack

URL = "https://github.com/Example/Arithmetic"
TASK = "What does increment do in arithmetic.py?"
FILES = {
    "arithmetic.py": b"def increment(value):\n    return value + 1\n",
    "tests/test_unit.py": b"raise AssertionError('Do not run project tests')\n",
}


class GitHubMonitor(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.local = self.enterContext(demo.repository(FILES))
        self.enterContext(patch.object(unified, "ROOT", self.root))
        self.enterContext(patch.dict(os.environ, DEEPSEEK_API_KEY="offline"))
        self.enterContext(
            patch("http.client.HTTPSConnection", side_effect=AssertionError("offline"))
        )
        self.fetch = self.enterContext(
            patch.object(web.github_source, "fetch", side_effect=self.copy)
        )
        self.ask = self.enterContext(patch.object(Meter, "ask", autospec=True))
        self.monitor = web.Monitor()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        if self.monitor._download:
            self.monitor._download.cleanup()

    def copy(self, url, target, *, cancel=None):
        # Copy only Git metadata. No working-tree file is present in the imported root.
        shutil.copytree(self.local / ".git", target / ".git")

    def connect(self, data=None):
        code, reply = self.monitor.connect(data or {"github": URL + ".git/"})
        self.assertEqual(code, 200, reply)
        return reply["repository"]

    def request(self, selection, intent="code"):
        return dict(
            selection=selection["id"],
            intent=intent,
            task=TASK,
            cap=0.25,
            show_output=False,
            live=True,
        )

    def run_task(self, selected, intent, task=TASK):
        code, reply = self.monitor.submit(dict(self.request(selected, intent), task=task))
        self.assertEqual(code, 202, reply)
        with self.monitor.lock:
            self.assertTrue(
                self.monitor.lock.wait_for(lambda: self.monitor.job.finished is not None, timeout=5)
            )
        code, view = self.monitor.events(reply["job"], 0)
        self.assertEqual(code, 200)
        self.assertFalse(view["running"])
        self.assertEqual(view["intent"], intent)
        self.assertEqual(view["repository"], {k: v for k, v in selected.items() if k != "id"})
        return view

    def test_bundled_selection_is_offline_and_requires_explicit_submission(self):
        status = self.monitor.status()
        self.assertEqual(status["sample_repo"], "cachetools")
        with patch.dict(os.environ, DEEPSEEK_API_KEY=""):
            selected = self.connect({"sample": "cachetools"})
            self.assertFalse(self.monitor.status()["ready"])
        self.assertEqual(selected["sample"], "cachetools")
        self.assertEqual(selected["name"], "tkem/cachetools")
        self.assertEqual(selected["commit"], "eadb91cc9d54a57d6738386bc5c575ff3c7d22ec")
        source = web.github_archive.read(self.monitor.repo, selected["commit"])
        self.assertEqual(len(source), selected["source_files"])
        self.assertIn("tests/test_tlru.py", source)
        self.assertIn("tests/test_ttl.py", source)
        self.assertIn("src/cachetools/__init__.py", source)
        self.assertEqual(source["LICENSE"], web.SAMPLE_ROOT.joinpath("LICENSE").read_bytes())
        old = self.monitor.repo
        refreshed = self.connect({"refresh": selected["id"]})
        self.assertFalse(old.exists())
        self.assertEqual(refreshed["commit"], selected["commit"])
        self.assertEqual(self.monitor.submit(self.request(selected))[0], 409)
        self.assertEqual(self.monitor.submit(dict(self.request(refreshed), live=False))[0], 400)
        self.assertIsNone(self.monitor.job)
        old = self.monitor.repo
        self.connect({"path": str(self.local)})
        self.assertFalse(old.exists())
        self.assertEqual(self.monitor.repo, self.local)
        self.fetch.assert_not_called()
        self.ask.assert_not_called()

    def test_bundled_selection_cannot_replace_a_fixed_or_trusted_root_on_error(self):
        fixed = web.Monitor(self.local)
        self.assertIsNone(fixed.status()["sample_repo"])
        self.assertEqual(fixed.connect({"sample": "cachetools"})[0], 409)
        selected = self.connect({"path": str(self.local)})
        for invalid in ("../cachetools", None, {}, "unknown"):
            self.assertEqual(self.monitor.connect({"sample": invalid})[0], 400)
        with patch.object(web, "SAMPLE_ROOT", self.root / "missing"):
            self.assertIsNone(self.monitor.status()["sample_repo"])
            self.assertEqual(self.monitor.connect({"sample": "cachetools"})[0], 400)
        self.assertEqual(self.monitor.selection, selected)
        self.assertFalse(self.monitor.selecting)
        self.fetch.assert_not_called()
        self.ask.assert_not_called()

    def test_editable_sample_uses_repository_routes_and_separate_history(self):
        selected = self.connect({"sample": "cachetools"})
        self.ask.return_value = (dict(content='{"answer":"A cache.","sources":[1]}'), {})
        view = self.run_task(selected, "analyze", "What is TTLCache?")
        self.assertEqual(view["result"]["answer"], "A cache.")
        self.fetch.assert_not_called()
        with (
            patch.object(unified.control, "locked", wraps=unified.control.locked) as lock,
            patch.object(unified, "work", side_effect=RuntimeError("stop here")) as worker,
        ):
            task = "Fix a paused TTLCache iterator and add regression coverage."
            self.run_task(selected, "code", task)
            self.assertEqual(worker.call_args.kwargs["meta"]["task"], task)
            self.assertIn("tests/test_ttl.py", unpack(worker.call_args.kwargs["packed"]))
            sample_stream = lock.call_args.args[0]
            manual = self.connect({"github": selected["url"]})
            self.fetch.assert_called_once()
            self.assertNotIn("sample", manual)
            self.run_task(manual, "code", task)
            self.assertNotEqual(lock.call_args.args[0], sample_stream)
            self.assertEqual(unpack(worker.call_args.kwargs["packed"]), FILES)
        self.ask.assert_called_once()

    def test_connect_refresh_and_return_to_local_cleanup(self):
        with patch.dict(os.environ, DEEPSEEK_API_KEY=""):
            selected = self.connect()
        first = self.monitor.repo
        self.fetch.assert_called_once()
        self.assertEqual(self.fetch.call_args.args[0], URL)
        self.assertEqual(first, self.fetch.call_args.args[1].resolve())
        self.assertEqual(selected["url"], URL)
        self.assertEqual(selected["name"], "Example/Arithmetic")
        self.assertEqual(selected["commit"], repository.inspect_repo(self.local)["commit"])
        self.assertEqual(selected["python_files"], 2)
        status = self.monitor.status()
        self.assertTrue(status["github"])
        self.assertTrue(status["can_analyze"])
        self.assertEqual(status["repo"], selected["name"])
        self.assertNotIn(str(first), str(status))
        self.assertFalse((first / "arithmetic.py").exists())
        self.assertEqual(self.monitor.connect({"path": str(first)})[0], 400)
        self.assertEqual(self.monitor.selection, selected)
        with patch.object(repository, "choose_repo", return_value=None):
            self.assertEqual(self.monitor.connect({"pick": True}), (200, {"cancelled": True}))
        self.assertEqual(self.monitor.selection, selected)
        self.assertTrue(first.is_dir())
        refreshed = self.connect({"refresh": selected["id"]})
        second = self.monitor.repo
        self.assertEqual(self.fetch.call_args.args[0], URL)
        self.assertNotEqual(selected["id"], refreshed["id"])
        self.assertNotEqual(first, second)
        self.assertFalse(first.parent.exists())
        self.assertEqual(self.monitor.connect({"refresh": selected["id"]})[0], 409)
        self.assertEqual(self.monitor.submit(self.request(selected))[0], 409)
        self.assertEqual(self.monitor.submit(self.request(selected, "analyze"))[0], 409)
        self.assertEqual(self.fetch.call_count, 2)
        local = self.connect({"path": str(self.local)})
        self.assertNotIn("url", local)
        self.assertFalse(second.parent.exists())
        self.assertTrue(self.local.is_dir())
        self.ask.assert_not_called()

    def test_failed_refresh_and_invalid_checkout_release_only_the_pending_download(self):
        selected = self.connect()
        original = self.monitor.repo

        def fail(url, target, *, cancel=None):
            target.mkdir()
            raise ValueError("Public repository unavailable.")

        for failure in (fail, lambda url, target, **kw: target.mkdir()):
            self.fetch.side_effect = failure
            code, error = self.monitor.connect({"refresh": selected["id"]})
            self.assertEqual(code, 400)
            pending = self.fetch.call_args.args[1]
            self.assertFalse(pending.parent.exists())
            self.assertNotIn(str(pending), str(error))
            self.assertEqual(self.monitor.selection, selected)
            self.assertTrue(original.is_dir())
            self.assertFalse(self.monitor.selecting)
        self.assertIsNone(self.monitor.job)
        self.ask.assert_not_called()

    def test_url_validation_and_fixed_workspace_precede_any_import(self):
        fixed = web.Monitor(self.local)
        self.assertFalse(fixed.status()["github"])
        self.assertEqual(fixed.connect({"github": URL})[0], 409)
        for body in (
            {"github": URL + "/tree/main"},
            {"github": URL, "path": str(self.local)},
            {"github": None},
        ):
            self.assertEqual(self.monitor.connect(body)[0], 400)
        self.fetch.assert_not_called()
        self.ask.assert_not_called()

    def test_code_pins_revision_and_shares_history_only_for_the_same_github_repo(self):
        def work(label, policy, actions, *, meta, packed, **kwargs):
            self.assertEqual(unpack(packed), FILES)
            return dict(
                task=meta,
                status="Submitted",
                changes={"arithmetic.py": "value = 2\n"},
                events=[],
                receipts=[],
                experience={"hits": []},
                policy=policy,
            )

        with (
            patch.object(unified, "work", side_effect=work) as worker,
            patch.object(unified, "schedule", return_value=("observe", {"reason": "no_cues"})),
            patch.object(unified.navigation_feedback, "verified", return_value="unverified"),
            patch.object(unified, "main", wraps=unified.main) as cli,
            patch.object(
                unified, "committed", side_effect=AssertionError("Use the pinned snapshot")
            ),
        ):
            selected = self.connect()
            first = self.monitor.repo
            result = self.run_task(selected, "code")
            self.assertIsNone(result["error"])
            self.assertEqual(result["result"]["history"], 0)
            self.assertEqual(result["result"]["next_history"], 1)
            cli.assert_called_once_with(
                [f"--repo={first}", f"--task={TASK}", "--cap=0.25", "--live"],
                expected_commit=selected["commit"],
                github_url=URL,
            )
            self.assertEqual(worker.call_args.kwargs["meta"]["source"], URL)
            same = self.connect({"refresh": selected["id"]})
            self.assertNotEqual(first, self.monitor.repo)
            repeated = self.run_task(same, "code")
            self.assertIsNone(repeated["error"])
            self.assertEqual(repeated["result"]["history"], 1)
            self.assertEqual(repeated["result"]["decision"], "duplicate")
            other = self.connect({"github": URL + "-other"})
            unrelated = self.run_task(other, "code")
            self.assertIsNone(unrelated["error"])
            self.assertEqual(unrelated["result"]["history"], 0)
        self.ask.assert_not_called()

    def test_read_only_question_uses_one_metered_request_without_work_or_learning(self):
        answer = "It adds one to the input value."

        def reply(meter, scope, messages, *, limit):
            self.assertTrue(scope.startswith("analysis/"))
            self.assertEqual(meter.cap, 25_000_000)
            request = json.loads(messages[1]["content"])
            self.assertEqual(request["question"], TASK)
            self.assertEqual([x["path"] for x in request["excerpts"]], ["arithmetic.py"])
            self.assertIn("return value + 1", request["excerpts"][0]["text"])
            meter.account("question", reserve=300)
            meter.account("question", paid=240)
            return dict(content=json.dumps(dict(answer=answer, sources=[1]))), dict(
                input=8, output=3
            )

        self.ask.side_effect = reply
        selected = self.connect()
        with (
            patch.object(unified, "main") as cli,
            patch.object(unified, "run_job") as runner,
            patch.object(unified.control, "commit") as learn,
            patch.object(unified, "Box") as box,
        ):
            view = self.run_task(selected, "analyze")
            cli.assert_not_called()
            runner.assert_not_called()
            learn.assert_not_called()
            box.assert_not_called()
        self.ask.assert_called_once()
        self.assertIsNone(view["error"])
        result = view["result"]
        self.assertEqual(result["status"], "Analyzed")
        self.assertEqual(result["decision"], "read_only")
        self.assertEqual(result["paid_cny"], 240 / 1e8)
        self.assertEqual(result["answer"], answer)
        self.assertEqual(result["sources"], [dict(path="arithmetic.py", start=1, end=2)])
        self.assertNotIn("patch", result)
        self.assertNotIn("return value + 1", str(view))
        self.assertEqual(view["events"][-1]["kind"], "finished")
        self.assertFalse((self.root / "unified").exists())
        self.assertFalse((self.monitor.repo / "arithmetic.py").exists())

    def test_repo_switch_uses_the_new_language_and_question_only(self):
        self.ask.return_value = (dict(content='{"answer":"Read the source.","sources":[1]}'), {})
        for name, data, question in (
            (
                "format.ts",
                b"export const titleCase = (s) => s.toUpperCase();",
                "Explain titleCase()",
            ),
            (
                "math.go",
                b"package math\nfunc Twice(n int) int { return n * 2 }",
                "What is Twice()?",
            ),
            ("README.md", b"# Install\nUse make.", "How do I install it?"),
        ):
            with self.subTest(name=name):
                self.local = self.enterContext(demo.repository({name: data}))
                selected = self.connect({"github": URL + "-" + name})
                self.assertEqual((selected["python_files"], selected["source_files"]), (0, 1))
                view = self.run_task(selected, "analyze", question)
                self.assertIsNone(view["error"])
                self.assertEqual(view["result"]["sources"][0]["path"], name)
                payload = json.loads(self.ask.call_args.args[2][1]["content"])
                self.assertEqual(payload["question"], question)
                self.assertEqual([item["path"] for item in payload["excerpts"]], [name])
        self.assertEqual(self.ask.call_count, 3)
        self.assertFalse((self.root / "unified").exists())

    def test_invalid_intent_missing_consent_or_shifted_analysis_snapshot_cannot_bill(self):
        selected = self.connect()
        body = self.request(selected, "analyze")
        for invalid in (dict(body, intent="other"), dict(body, live=False), dict(body, github=URL)):
            self.assertEqual(self.monitor.submit(invalid)[0], 400)
        with patch.object(repository, "snapshot", return_value=("new-commit", FILES)):
            result = self.run_task(selected, "analyze")
        self.assertIn("commit changed", result["error"])
        self.assertIsNone(result["result"])
        self.assertFalse((self.root / "analysis").exists())
        self.ask.assert_not_called()

    def test_local_analysis_ignores_dirty_files_and_does_not_retry_a_bad_response(self):
        selected = self.connect({"path": str(self.local)})
        (self.local / "arithmetic.py").write_text("uncommitted_value = 42\n")
        (self.local / "untracked.py").write_text("untracked_value = 13\n")
        self.ask.return_value = (dict(content='{"answer":"Uncited.","sources":[99]}'), {})
        view = self.run_task(selected, "analyze")
        self.ask.assert_called_once()
        request = self.ask.call_args.args[2][1]["content"]
        self.assertIn("return value + 1", request)
        self.assertNotIn("uncommitted_value", request)
        self.assertNotIn("untracked_value", request)
        self.assertIn("valid source references", view["error"])
        self.assertEqual(view["result"]["status"], "error")
        self.assertNotIn("Uncited.", str(view))
        self.assertFalse((self.root / "unified").exists())
        self.fetch.assert_not_called()

    def test_analysis_error_does_not_repeat_provider_diagnostics(self):
        selected = self.connect()
        self.ask.side_effect = ValueError("private-provider-message")
        view = self.run_task(selected, "analyze")
        self.assertNotIn("private-provider-message", str(view))
        self.assertIn("provider settings", view["error"])
        self.ask.assert_called_once()

    def test_same_url_reuses_only_the_current_commit_and_invalidates_old_id(self):
        selected = self.connect()
        original = self.monitor.repo
        code, body = self.monitor.connect(dict(github=URL.lower()))
        self.assertEqual(code, 200)
        self.assertTrue(body["reused"])
        same = body["repository"]
        self.assertEqual(same["commit"], selected["commit"])
        self.assertEqual(original, self.monitor.repo)
        self.assertNotEqual(selected["id"], same["id"])
        self.assertEqual(self.monitor.submit(self.request(selected))[0], 409)
        self.fetch.assert_called_once()
        self.connect({"refresh": same["id"]})
        self.assertEqual(self.fetch.call_count, 2)
        self.assertNotEqual(original, self.monitor.repo)

    def test_cancel_in_progress_keeps_previous_snapshot_and_skips_fallback(self):
        selected = self.connect()
        started = threading.Event()

        def wait(url, target, *, cancel):
            started.set()
            if not cancel.wait(timeout=3):
                raise AssertionError("Missing cancellation")
            raise web.github_source.DownloadError("timeout")

        self.fetch.side_effect = wait
        request_id = "a" * 32
        result = []
        with patch.object(web.github_archive, "fetch") as fallback:
            thread = threading.Thread(
                target=lambda: result.append(
                    self.monitor.connect(dict(github=URL + "-changed", request_id=request_id))
                )
            )
            thread.start()
            self.assertTrue(started.wait(2))
            self.assertEqual(self.monitor.status()["connection"], dict(id=request_id, stage="git"))
            self.assertEqual(self.monitor.connect({"cancel": "b" * 32})[0], 409)
            self.assertEqual(
                self.monitor.connect({"cancel": request_id}), (200, dict(cancelled=True))
            )
            thread.join(timeout=4)
            self.assertEqual(result, [(200, dict(cancelled=True))])
            self.assertIsNone(self.monitor.status()["connection"])
            self.assertEqual(self.monitor.selection, selected)
            fallback.assert_not_called()
            self.ask.assert_not_called()

    def test_fallback_supports_analysis_and_coding_on_the_pinned_commit(self):
        self.fetch.side_effect = web.github_source.DownloadError("timeout")

        def download(url, target, *, cancel):
            self.assertEqual(url, URL)
            self.assertEqual(self.monitor.status()["connection"]["stage"], "archive")
            target.mkdir()
            return dict(commit="c" * 40, branch="main", python_files=2)

        with (
            patch.object(web.github_archive, "fetch", side_effect=download),
            patch.object(web.github_archive, "read", return_value=FILES) as read,
        ):
            selected = self.connect()
            self.assertEqual(selected["transport"], "archive")
            self.assertIsNone(self.monitor.status()["connection"])
            self.ask.return_value = (dict(content='{"answer":"Adds one.","sources":[1]}'), {})
            view = self.run_task(selected, "analyze")
            self.assertEqual(view["result"]["answer"], "Adds one.")
            read.assert_called_once_with(self.monitor.repo, selected["commit"])
            with patch.object(unified, "work", side_effect=RuntimeError("stop here")) as work:
                self.run_task(selected, "code")
                self.assertEqual(work.call_args.kwargs["meta"]["base"], selected["commit"])
                self.assertEqual(unpack(work.call_args.kwargs["packed"]), FILES)
                self.assertEqual(read.call_count, 2)
            self.ask.assert_called_once()
