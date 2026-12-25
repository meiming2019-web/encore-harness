"""Exercise HTTP parsing and background event delivery without sockets or providers."""

import io
import json
import os
import threading
import time
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from encore_harness import activity, web
from encore_harness.engine.core import digest, sha

HOST = "127.0.0.1:8765"
REQUEST = {"task": "Fix a parsing bug", "cap": 0.5, "live": True}
CHECKOUT = dict(name="checkout", branch="main", commit="a" * 40, python_files=2)


class Connection:
    """Minimal in-memory socket for BaseHTTPRequestHandler."""

    def __init__(self, payload):
        self.payload = io.BytesIO(payload)
        self.sent = bytearray()

    def makefile(self, *args):
        return self.payload

    def settimeout(self, timeout):
        pass

    def sendall(self, data):
        self.sent.extend(data)


class WebTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"DEEPSEEK_API_KEY": "key-for-offline-test"}))
        self.real_inspect = web.repository.inspect_repo
        self.inspect = self.enterContext(
            patch.object(web.repository, "inspect_repo", return_value=CHECKOUT)
        )
        self.monitor = web.Monitor(Path("/trusted/checkout"))
        self.server = SimpleNamespace(server_port=8765, monitor=self.monitor)
        self.run = self.enterContext(patch.object(web.unified, "main"))

    def request(self, path, body=None, **headers):
        method = "POST" if body is not None else "GET"
        base = {"Host": HOST}
        raw = b""
        if method == "POST":
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            base.update(
                {
                    "Origin": "http://" + HOST,
                    "X-Encore-UI": "1",
                    "Content-Type": "application/json",
                    "Content-Length": str(len(raw)),
                }
            )
        fields = "".join(f"{k}: {v}\r\n" for k, v in (base | headers).items() if v is not None)
        connection = Connection(f"{method} {path} HTTP/1.1\r\n{fields}\r\n".encode() + raw)
        web.Handler(connection, ("127.0.0.1", 9999), self.server)
        head, data = bytes(connection.sent).split(b"\r\n\r\n", 1)
        self.assertIn(b"Cache-Control: no-store", head)
        self.assertNotIn(b"Access-Control-Allow-Origin", head)
        self.assertNotIn(b"key-for-offline-test", data)
        return int(head.split()[1]), json.loads(data) if b"application/json" in head else data

    def wait(self, job):
        limit = time.monotonic() + 3
        while time.monotonic() < limit:
            code, view = self.request(f"/api/events?job={job}")
            self.assertEqual(code, 200)
            if not view["running"]:
                return view
            time.sleep(0.005)
        self.fail("worker did not return")

    def test_local_only_and_static_assets_are_allowlisted(self):
        self.assertEqual(self.request("/api/status", Host="attacker.invalid")[0], 403)
        self.assertEqual(self.request("/api/status", Origin="null")[0], 403)
        self.assertEqual(self.request("/api/status", **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        for path in (
            "/../web.py",
            "/%2e%2e/web.py",
            "/api/run",
            "/api/repository",
            "/.env",
            "/files/private",
        ):
            self.assertEqual(self.request(path)[0], 404)
        with patch.object(web, "files") as resource:
            resource.return_value.joinpath.return_value.read_bytes.return_value = b"<html>"
            self.assertEqual(self.request("/"), (200, b"<html>"))
            resource.return_value.joinpath.assert_called_once_with("ui", "index.html")
        for headers in (
            {"Host": "example.invalid"},
            {"Origin": None},
            {"Origin": "http://localhost:8765"},
            {"X-Encore-UI": None},
            {"X-Encore-UI": "0"},
            {"Sec-Fetch-Site": "cross-site"},
        ):
            self.assertEqual(self.request("/api/run", REQUEST, **headers)[0], 403)
            self.assertEqual(self.request("/api/repository", {"pick": True}, **headers)[0], 403)
        self.assertEqual(
            self.request("/api/run", REQUEST, **{"Content-Type": "text/plain"})[0], 415
        )
        self.run.assert_not_called()

    def test_cross_task_history_is_local_read_only_and_unavailable_in_fixed_mode(self):
        snapshot = dict(schema=1, streams=[], skipped=0, truncated=False)
        with patch.object(web.memory_index, "index", return_value=snapshot) as read:
            self.assertEqual(self.request("/api/memory")[0], 403)
            self.server.monitor = web.Monitor()
            self.assertEqual(self.request("/api/memory?path=other")[0], 400)
            self.assertEqual(self.request("/api/memory", {})[0], 404)
            self.assertEqual(self.request("/api/memory", Host="example.org")[0], 403)
            self.assertEqual(self.request("/api/memory", Origin="null")[0], 403)
            read.assert_not_called()
            before = self.server.monitor.status()
            self.assertEqual(self.request("/api/memory"), (200, snapshot))
            read.assert_called_once_with(web.unified.ROOT, include_global=True)
            read.side_effect = OSError("private history path")
            code, response = self.request("/api/memory")
            self.assertEqual(code, 409)
            self.assertNotIn("private history path", str(response))
            self.assertEqual(before, self.server.monitor.status())
            self.run.assert_not_called()
            for name in ("/memory.js", "/memory.css"):
                self.assertEqual(self.request(name)[0], 200)

    def test_repair_example_is_read_only_and_separate_from_live_work(self):
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("http.client.HTTPSConnection", side_effect=AssertionError("offline")),
        ):
            snapshot = self.monitor.status()
            code, case = self.request("/api/repair-case")
            self.assertEqual(code, 200)
            self.assertEqual(self.monitor.status(), snapshot)
            self.assertEqual(self.request("/api/repair-case?path=untrusted")[0], 400)
            self.assertEqual(self.request("/api/repair-case", {})[0], 404)
            self.assertEqual(self.request("/api/repair-case", Host="example.org")[0], 403)
            for name in ("xml-results.json", "xml-memory.json", "xml-context.json"):
                self.assertEqual(self.request("/" + name)[0], 404)
            self.run.assert_not_called()
        self.assertEqual(len(case["history"]), 23)
        self.assertEqual(len(case["requests"]), 14)
        self.assertEqual(
            case["sizes"], dict(raw=205391, sent=134883, folding=69616, references=892)
        )
        runs = case["recorded"]["runs"]
        self.assertEqual([r["calls"] for r in runs], [15, 26, 14])
        self.assertEqual([r["accepted"] for r in runs], [True, False, True])
        self.assertEqual([r["selected_pass"] for r in runs], [5, 2, 3])
        self.assertEqual([runs[2]["acceptance"], runs[2]["regression"]], [57, 55])
        self.assertEqual(runs[2]["units"], 2468768)
        self.assertNotIn("messages", json.dumps(case))

    def test_repair_example_rejects_mismatched_decisions(self):
        with patch.object(web.repair_case.context_replay, "recompute", return_value=[]):
            self.assertEqual(self.request("/api/repair-case")[0], 409)
        with patch.object(web.repair_case, "RESULTS", "changed"):
            self.assertEqual(self.request("/api/repair-case")[0], 409)
        self.run.assert_not_called()

    def test_xml_selection_pins_the_pre_fix_source_and_requires_a_new_run(self):
        body = {"sample": "xmltodict"}
        self.assertEqual(self.request("/api/status")[1]["sample_repos"], [])
        self.assertEqual(self.request("/api/repository", body)[0], 409)
        self.server.monitor = self.monitor = web.Monitor()
        with (
            patch.dict(os.environ, DEEPSEEK_API_KEY=""),
            patch("http.client.HTTPSConnection", side_effect=AssertionError("offline")),
            patch.object(web.github_source, "fetch", side_effect=AssertionError("offline")),
        ):
            status = self.request("/api/status")[1]
            self.assertEqual(status["sample_repos"], ["cachetools", "xmltodict"])
            code, reply = self.request("/api/repository", body)
            self.assertEqual(code, 200, reply)
            self.addCleanup(self.monitor._download.cleanup)
            selected = reply["repository"]
            self.assertEqual(selected["name"], "martinblech/xmltodict")
            self.assertEqual(selected["sample"], "xmltodict")
            self.assertEqual(selected["commit"], "57bc91d66cf99202744a4dd270a97b39418b4bea")
            old = self.monitor.repo
            source = web.github_archive.read(old, selected["commit"])
            self.assertEqual(source["LICENSE"], web.XML_ROOT.joinpath("LICENSE").read_bytes())
            self.assertIn("tests/test_xmltodict.py", source)
            self.assertIn("tests/test_dicttoxml.py", source)
            # All 14 original files, with no solution or evaluator overlays.
            self.assertEqual(
                digest({name: sha(data) for name, data in source.items()}),
                "64f834a3d3a0dba2dee397fa87d7dc2a0cf34e7d9a30767c45cfeafa9ede4a17",
            )
            code, reply = self.request("/api/repository", {"refresh": selected["id"]})
            self.assertEqual(code, 200, reply)
            self.addCleanup(self.monitor._download.cleanup)
            fresh = reply["repository"]
            self.assertNotEqual(fresh["id"], selected["id"])
            self.assertEqual(fresh, dict(selected, id=fresh["id"]))
            self.assertFalse(old.exists())
            self.assertIsNone(self.monitor.job)
        request = dict(REQUEST, selection=fresh["id"], show_output=False)
        self.assertEqual(self.request("/api/run", dict(request, live=False))[0], 400)
        stale = dict(request, selection=selected["id"])
        self.assertEqual(self.request("/api/run", stale)[0], 409)
        self.run.assert_not_called()
        self.run.side_effect = lambda *a, **kw: print('{"status":"LimitsExceeded"}')
        code, result = self.request("/api/run", request)
        self.assertEqual(code, 202)
        view = self.wait(result["job"])
        self.assertIsNone(view["error"])
        self.assertEqual(view["result"]["status"], "LimitsExceeded")
        self.run.assert_called_once()
        self.assertTrue(self.run.call_args.kwargs["bundled"])
        self.assertTrue(self.run.call_args.kwargs["from_archive"])
        self.assertEqual(self.run.call_args.kwargs["expected_commit"], selected["commit"])
        self.assertIn("--task=" + REQUEST["task"], self.run.call_args.args[0])

    def test_invalid_xml_snapshot_preserves_connected_repository(self):
        _, selected = self.select_checkout()
        broken = Path(self.enterContext(TemporaryDirectory()))
        with patch.object(web, "XML_ROOT", broken):
            self.assertEqual(self.request("/api/status")[1]["sample_repos"], ["cachetools"])
            (broken / "manifest.json").write_bytes(
                web.SAMPLE_ROOT.joinpath("manifest.json").read_bytes()
            )
            (broken / "snapshot.tgz").write_bytes(
                web.SAMPLE_ROOT.joinpath("snapshot.tgz").read_bytes()
            )
            code, reply = self.request("/api/repository", {"sample": "xmltodict"})
            self.assertEqual(code, 400, reply)
        self.assertEqual(self.request("/api/status")[1]["repository"], selected)
        self.run.assert_not_called()

    def select_checkout(self):
        self.server.monitor = self.monitor = web.Monitor()
        self.inspect.side_effect = self.real_inspect
        repo = self.enterContext(web.demo.repository())
        code, reply = self.request("/api/repository", {"path": str(repo)})
        self.assertEqual(code, 200)
        return repo, reply["repository"]

    def test_selection_is_local_metadata_only_and_requires_fresh_consent(self):
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
            repo, selected = self.select_checkout()
            self.assertFalse(self.request("/api/status")[1]["ready"])
        self.assertEqual(selected, dict(self.real_inspect(repo), id=selected["id"]))
        self.assertEqual(selected["python_files"], len(web.demo.ORIGINAL))
        status = self.request("/api/status")[1]
        self.assertTrue(status["ready"])
        self.assertFalse(status["fixed_repo"])
        self.assertEqual(status["repository"], selected)
        self.assertNotIn(str(repo), str(status))
        self.assertNotIn("tests/test_renderer.py", str(selected))
        body = dict(REQUEST, selection=selected["id"], show_output=False)
        for invalid in (
            REQUEST,
            dict(body, selection=None),
            dict(body, show_output=1),
            dict(body, path=str(repo)),
            dict(body, live=False),
            dict(body, task="password='abc'"),
        ):
            self.assertEqual(self.request("/api/run", invalid)[0], 400)
        self.assertEqual(self.request("/api/repository", {"refresh": "stale"})[0], 409)
        code, reply = self.request("/api/repository", {"refresh": selected["id"]})
        self.assertEqual(code, 200)
        self.assertNotEqual(reply["repository"]["id"], selected["id"])
        self.assertEqual(self.request("/api/run", body)[0], 409)
        self.run.assert_not_called()

    def test_bad_path_and_cancel_preserve_the_previous_selection(self):
        repo, selected = self.select_checkout()
        for invalid in (
            {},
            [],
            {"path": 1},
            {"path": "relative"},
            {"path": "/bad\x00path"},
            {"path": str(repo / "missing")},
            {"path": str(repo / "tests")},
            {"path": str(repo), "pick": True},
            {"pick": 1},
        ):
            code, reply = self.request("/api/repository", invalid)
            self.assertEqual(code, 400)
            self.assertNotIn(str(repo), str(reply))

        def cancel():
            self.assertEqual(self.request("/api/repository", {"path": str(repo)})[0], 409)
            body = dict(REQUEST, selection=selected["id"], show_output=False)
            self.assertEqual(self.request("/api/run", body)[0], 409)
            return None

        with patch.object(web.repository, "choose_repo", side_effect=cancel) as picker:
            self.assertEqual(
                self.request("/api/repository", {"pick": True}), (200, {"cancelled": True})
            )
            picker.assert_called_once_with()
        self.assertEqual(self.request("/api/status")[1]["repository"], selected)
        with patch.object(web.repository, "choose_repo", return_value=repo):
            code, picked = self.request("/api/repository", {"pick": True})
            self.assertEqual(code, 200)
            self.assertNotEqual(picked["repository"]["id"], selected["id"])
        self.run.assert_not_called()

    def test_fixed_repo_cannot_be_replaced_and_changed_commit_needs_refresh(self):
        root = Path(self.enterContext(TemporaryDirectory())) / "checkout"
        root.mkdir()
        self.server.monitor = self.monitor = web.Monitor(root)
        status = self.request("/api/status")[1]
        self.assertTrue(status["fixed_repo"])
        self.assertFalse(status["native_picker"])
        selected = status["repository"]["id"]
        with patch.object(web.repository, "choose_repo") as picker:
            for body in ({"pick": True}, {"path": "/other"}):
                self.assertEqual(self.request("/api/repository", body)[0], 409)
            picker.assert_not_called()
        self.inspect.return_value = dict(CHECKOUT, commit="b" * 40)
        task = dict(REQUEST, selection=selected, show_output=False)
        self.assertEqual(self.request("/api/run", task)[0], 409)
        self.assertEqual(self.request("/api/run", REQUEST)[0], 409)
        code, current = self.request("/api/repository", {"refresh": selected})
        self.assertEqual(code, 200)
        self.assertEqual(current["repository"]["commit"], "b" * 40)
        self.assertEqual(self.request("/api/run", task)[0], 409)
        self.run.assert_not_called()

    def test_local_output_is_opt_in_and_completed_job_keeps_its_own_snapshot(self):
        repo, selected = self.select_checkout()
        output = Path(self.enterContext(TemporaryDirectory())).resolve() / "result.diff"
        output.write_text("+return 17\n")

        def execute(argv, *, expected_commit):
            activity.emit("read", "Read", "Read a module.", output={"command": "cat module.py"})
            print(json.dumps(dict(status="Submitted", output=str(output))))

        self.run.side_effect = execute
        for show in (False, True):
            body = dict(REQUEST, selection=selected["id"], show_output=show)
            code, result = self.request("/api/run", body)
            self.assertEqual(code, 202)
            view = self.wait(result["job"])
            self.assertIsNone(view["error"])
            self.assertEqual(view["repository"], self.real_inspect(repo))
            self.assertIs(view["show_output"], show)
            self.assertEqual("output" in view["events"][0], show)
            self.assertEqual("patch" in view["result"], show)
            self.assertEqual(self.run.call_args.kwargs, dict(expected_commit=selected["commit"]))
            self.assertEqual(self.run.call_args.args[0][0], f"--repo={repo}")
        self.assertEqual(view["events"][0]["output"]["command"], "cat module.py")
        self.assertEqual(view["result"]["patch"], output.read_text())
        other = self.enterContext(web.demo.repository())
        self.assertEqual(self.request("/api/repository", {"path": str(other)})[0], 200)
        self.assertEqual(self.wait(result["job"])["repository"], view["repository"])
        self.assertEqual(self.request("/api/status")[1]["repo"], other.name)

    def test_commit_race_is_reported_without_retrying(self):
        self.run.side_effect = web.unified.RepositoryChanged("private diagnostic")
        code, result = self.request("/api/run", REQUEST)
        self.assertEqual(code, 202)
        view = self.wait(result["job"])
        self.assertIn("commit changed", view["error"])
        self.assertNotIn("private diagnostic", str(view))
        self.assertIsNone(view["result"])
        self.run.assert_called_once()

    def test_explicit_live_consent_and_fixed_repo_are_required(self):
        for body in (
            {},
            b"{bad",
            b"x" * (web.MAX_BODY + 1),
            {"task": "repair", "cap": 1},
            dict(REQUEST, live=1),
            dict(REQUEST, live=False),
            dict(REQUEST, task="  "),
            dict(REQUEST, repo="/other"),
            dict(REQUEST, cap=None),
            dict(REQUEST, cap=float("nan")),
            dict(REQUEST, cap=101),
            dict(REQUEST, cap=0),
            dict(REQUEST, cap=True),
        ):
            self.assertEqual(self.request("/api/run", body)[0], 400)
        self.monitor.repo = None
        self.assertFalse(self.request("/api/status")[1]["ready"])
        self.assertEqual(self.request("/api/run", REQUEST)[0], 409)
        self.monitor.repo = Path("/trusted/checkout")
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(self.request("/api/status")[1]["has_key"])
            self.assertEqual(self.request("/api/run", REQUEST)[0], 409)
        self.run.assert_not_called()

    def test_files_require_explicit_consent_safe_source_and_provider(self):
        self.monitor.repo = None
        status = self.request("/api/status")[1]
        self.assertTrue(status["can_submit_files"])
        body = dict(REQUEST, files=[dict(path="main.py", content="x = 1\n")])
        for invalid in (
            dict(body, live=False),
            dict(body, cap=0),
            dict(body, task="x" * 8001),
            dict(body, task="Authorization: secret"),
            dict(body, example="renderer"),
            dict(body, repo="/local"),
            dict(body, files=[]),
            dict(body, files=[dict(path="../x.py", content="x")]),
            dict(body, files=[dict(path="x.py", content="api_key='not-a-real-key'")]),
        ):
            self.assertEqual(self.request("/api/run", invalid)[0], 400)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(self.request("/api/run", body)[0], 409)
        self.run.assert_not_called()
        self.assertIsNone(self.monitor.job)

    def test_browser_files_use_a_disposable_copy_and_report_check_outcomes(self):
        body = dict(REQUEST, files=[dict(path="main.py", content="def total(): return 12345\n")])
        paths = []

        def run(argv):
            root = Path(argv[0].removeprefix("--repo="))
            paths.append(root)
            self.assertEqual((root / "main.py").read_text(), body["files"][0]["content"])
            activity.action("main", "cat main.py", {"main.py": b""})
            activity.finish(dict(branch="policy", decision="observe"), 12, True)
            print(json.dumps(dict(status="Submitted", output="/local/result.diff")))

        self.run.side_effect = run
        for outcome in (None, False, True):
            if outcome is not None:
                body["files"] = body["files"][:1] + [dict(path="test_main.py", content="assert 1")]
            check = dict(passed=outcome, summary="Check result", patch="full patch")
            with patch.object(web.submission, "verify", return_value=check) as verify:
                code, job = self.request("/api/run", body)
                self.assertEqual(code, 202)
                view = self.wait(job["job"])
            self.assertTrue(view["upload"])
            self.assertFalse(view["example"])
            self.assertIsNone(view["error"])
            self.assertIs(view["result"]["accepted_by_independent_tests"], outcome)
            self.assertEqual(view["task"], REQUEST["task"])
            self.assertEqual(view["filenames"], [f["path"] for f in body["files"]])
            self.assertNotIn("12345", str(view))
            self.assertNotIn("12345", str(self.request("/api/status")))
            self.assertNotIn("/trusted/checkout", str(self.run.call_args))
            self.assertEqual(view["events"][0]["output"]["command"], "cat main.py")
            self.assertEqual(view["result"]["patch"], "full patch")
            self.assertFalse(paths[-1].exists())
            self.assertFalse(self.monitor.job.source)
            actual_task = self.run.call_args.args[0][1].removeprefix("--task=")
            self.assertEqual(verify.call_args.args[2], actual_task)
            self.assertEqual("Run the original tests" in actual_task, outcome is not None)
            self.assertEqual(
                view["events"][-1]["title"] == "Original tests passed", outcome is True
            )
        self.assertEqual(len(set(paths)), 3)

    def test_demo_is_fixed_and_never_uses_a_bound_private_checkout(self):
        body = dict(example="renderer", cap=web.EXAMPLE_CAP, live=True)
        for invalid in (
            dict(body, live=False),
            dict(body, cap=1),
            dict(body, task="Override the task"),
            dict(body, example="../file"),
            dict(body, repo="/private/checkout"),
        ):
            self.assertEqual(self.request("/api/run", invalid)[0], 400)
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(self.request("/api/run", body)[0], 409)
        self.run.assert_not_called()

        def fake(argv):
            activity.action("main", "cat renderer.py", web.demo.ORIGINAL)
            activity.finish(dict(branch="policy", decision="observe"), 12, True)
            print(
                json.dumps(
                    dict(status="Submitted", output="/sample/result.diff", decision="observe")
                )
            )

        self.run.side_effect = fake
        check = dict(passed=True, summary="2 of 2 passed", patch="example diff")
        with (
            patch.object(web.demo, "repository", return_value=nullcontext(Path("/sample"))),
            patch.object(web.demo, "verify", return_value=check) as verify,
        ):
            code, job = self.request("/api/run", body)
            self.assertEqual(code, 202)
            row = self.wait(job["job"])
        self.assertTrue(row["example"])
        self.assertTrue(row["result"]["accepted_by_independent_tests"])
        self.assertEqual(row["events"][0]["output"]["command"], "cat renderer.py")
        self.assertEqual(row["events"][-1]["output"]["patch"], "example diff")
        self.assertEqual(row["events"][-2]["phase"], "verify")
        self.assertEqual(row["events"][-1]["phase"], "finish")
        self.assertEqual(row["task"], web.demo.TASK)
        self.assertNotIn("/trusted/checkout", str(self.run.call_args))
        verify.assert_called_once_with(Path("/sample"), Path("/sample/result.diff"))
        self.assertEqual(self.request(f"/api/events?job={job['job']}&wait=2")[0], 400)
        self.assertEqual(
            self.request(f"/api/events?job={job['job']}&wait=1&after=0")[1]["events"], row["events"]
        )
        self.run.assert_called_once()

    def test_live_poll_reconnect_and_exclusive_worker(self):
        first = threading.Event()
        release = threading.Event()

        def stub(argv, *, expected_commit):
            activity.emit(
                "read",
                "Reading",
                "Inspecting the file.",
                actor="agent",
                impact="ordinary",
                output={"command": "cat private.py"},
            )
            first.set()
            release.wait(3)
            activity.emit(
                "guidance", "Using memory", "An approved tip matched.", impact="intervene"
            )
            print(
                json.dumps(dict(status="Submitted", output="/local/result.diff", secret="private"))
            )

        self.run.side_effect = stub
        self.assertEqual(self.request("/api/status")[1]["repo"], "checkout")
        status, result = self.request("/api/run", dict(REQUEST, task="--inspect"))
        self.assertEqual(status, 202)
        job = result["job"]
        try:
            self.assertTrue(first.wait(2))
            self.assertEqual(self.request("/api/status")[1]["job"], job)
            self.assertEqual(self.request("/api/run", REQUEST)[0], 409)
            current = self.monitor.selection["id"]
            self.assertEqual(self.request("/api/repository", {"refresh": current})[0], 409)
            code, before = self.request(f"/api/events?job={job}&after=0")
            self.assertEqual(code, 200)
            self.assertTrue(before["running"])
            self.assertIsNone(before["result"])
            self.assertEqual(before["next"], 1)
            self.assertEqual(before["events"][0]["actor"], "agent")
            self.assertNotIn("output", before["events"][0])
            self.assertFalse(before["example"])
            self.assertGreaterEqual(before["events"][0]["elapsed_ms"], 0)
            self.assertEqual(self.request(f"/api/events?job={job}&after=-1")[0], 400)
            self.assertEqual(self.request(f"/api/events?job={job}&after=12")[0], 400)
            self.assertEqual(self.request("/api/events?job=other")[0], 404)
        finally:
            release.set()
        final = self.wait(job)
        self.run.assert_called_once_with(
            ["--repo=/trusted/checkout", "--task=--inspect", "--cap=0.5", "--live"],
            expected_commit=CHECKOUT["commit"],
        )
        self.assertEqual(final["next"], 2)
        self.assertIsNone(final["error"])
        self.assertEqual(final["result"], dict(status="Submitted", output="/local/result.diff"))
        tail = self.request(f"/api/events?job={job}&after=1")[1]
        self.assertEqual(tail["events"], final["events"][1:])
        self.assertEqual(tail["events"][0]["impact"], "intervene")
        self.assertEqual(self.request(f"/api/events?job={job}&after=2")[1]["events"], [])

    def test_draft_and_exception_do_not_expose_exception_or_private_fields(self):
        def review(argv, *, expected_commit):
            print(
                json.dumps(
                    dict(status="Budget", review_recommended=True, secret="key-for-offline-test")
                )
            )
            raise SystemExit(3)

        self.run.side_effect = review
        first = self.request("/api/run", REQUEST)[1]["job"]
        result = self.wait(first)
        self.assertTrue(result["result"]["review_recommended"])
        self.assertIsNone(result["error"])
        self.run.side_effect = RuntimeError("key-for-offline-test")
        latest = self.request("/api/run", REQUEST)[1]["job"]
        self.assertNotEqual(first, latest)
        self.assertEqual(self.request(f"/api/events?job={first}")[0], 404)
        self.assertTrue(self.wait(latest)["error"])

    def test_server_binds_only_to_loopback_and_rejects_repo_subdirectories(self):
        with patch.object(web, "ThreadingHTTPServer") as server, redirect_stdout(io.StringIO()):
            web.main(["--port", "8010"])
            server.assert_called_once_with(("127.0.0.1", 8010), web.Handler)
            self.assertFalse(server.return_value.__enter__.return_value.monitor.status()["ready"])
            with (
                patch.object(web.repository, "inspect_repo", side_effect=ValueError),
                redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                web.main(["--repo", "/trusted/subdirectory"])
            self.assertEqual(server.call_count, 1)


class PackagedMonitor(unittest.TestCase):
    def test_web_assets_and_recordings_are_present_and_do_not_contain_private_events(self):
        folder = web.files("encore_harness").joinpath("ui")
        for name, _ in web.ASSETS.values():
            self.assertTrue(folder.joinpath(name).is_file(), name)
        samples = json.loads(folder.joinpath("replay.json").read_text())
        self.assertEqual(len(samples["jobs"]), 9)
        self.assertIn("scripted", samples["source"])
        for job in samples["jobs"]:
            rows = job["events"]
            self.assertEqual(rows[-1]["kind"], "finished")
            times = [r["elapsed_ms"] for r in rows]
            self.assertEqual(times, sorted(times))
            for row in rows:
                self.assertLessEqual(set(row), web.EVENT_FIELDS | {"elapsed_ms"})
                self.assertFalse({"tokens", "paid_cny"} & row.keys())
        self.assertNotIn("/Users/", json.dumps(samples))
        for number, kind in ((6, "promote"), (7, "recall"), (8, "rollback")):
            self.assertTrue(
                any(
                    r["kind"] == kind and r.get("worker") != "shadow"
                    for r in samples["jobs"][number - 1]["events"]
                )
            )
        self.assertFalse(any(e["kind"] == "recall" for e in samples["jobs"][-1]["events"]))

    def test_replay_step_outputs_are_complete_and_respect_event_order(self):
        folder = web.files("encore_harness").joinpath("ui")
        samples = json.loads(folder.joinpath("replay.json").read_text())
        permitted = {
            "command",
            "console",
            "exit",
            "patch",
            "hint",
            "memory",
            "steps",
            "tool",
            "rule",
            "facts",
        }
        for job in samples["jobs"]:
            events, outputs = job["events"], job["outputs"]
            self.assertEqual(set(outputs), {str(i + 1) for i in range(len(events))})
            pending = {}
            patches = {}
            for step, event in enumerate(events, 1):
                worker = event.get("worker", "main")
                kind = event["kind"]
                output = outputs[str(step)]
                self.assertTrue(output)
                self.assertLessEqual(set(output), permitted)
                self.assertLessEqual(len(json.dumps(output)), 2000)
                for key, value in output.get("facts", []):
                    self.assertIsInstance(key, str)
                    self.assertIsInstance(value, str)
                self.assertEqual("hint" in output, kind == "recall")
                self.assertEqual("console" in output, kind in {"tests_passed", "tests_failed"})
                self.assertEqual("patch" in output, kind in {"edited", "submitted", "finished"})
                if kind in {"edit", "test"}:
                    self.assertEqual(set(output), {"command"})
                    pending[worker] = output["command"]
                if kind in {"tests_passed", "tests_failed"}:
                    self.assertEqual(pending.pop(worker), output["command"])
                    failed = kind == "tests_failed"
                    self.assertEqual(output["exit"], int(failed))
                    self.assertIn("1 failed, 1 passed" if failed else "2 passed", output["console"])
                if kind == "edited":
                    self.assertIn(job["module"] + ".py", pending.pop(worker))
                    self.assertIn("+++ b/" + job["module"] + ".py", output["patch"])
                    self.assertEqual(output["exit"], 0)
                    patches[worker] = output["patch"]
                if kind in {"submitted", "finished"}:
                    self.assertEqual(output["patch"], patches[worker])
                if kind == "model":
                    self.assertEqual(set(output), {"facts"})
                    self.assertIn(["Response", "Pending"], output["facts"])
            self.assertFalse(pending)
            self.assertNotRegex(
                json.dumps(outputs),
                r"offline-fixture|/Users/|/private/|/tmp/|/home/|[0-9a-f]{32,}|api_key|bearer ",
            )

    def test_replay_lesson_decisions_and_worker_patches_match_the_fixture(self):
        folder = web.files("encore_harness").joinpath("ui")
        samples = json.loads(folder.joinpath("replay.json").read_text())
        jobs = samples["jobs"]
        lesson = jobs[1]["outputs"]["17"]
        self.assertEqual(lesson["memory"], samples["memory"])
        self.assertTrue(lesson["steps"])
        self.assertIn("def analyze", lesson["tool"])
        self.assertIn("def analyze", jobs[3]["outputs"]["17"]["rule"])
        use = jobs[6]["outputs"]
        self.assertNotIn("hint", use["4"])
        self.assertIn(lesson["memory"], use["6"]["hint"])
        self.assertIn("NameError", use["8"]["console"])
        self.assertIn("renderer.py:4", use["8"]["console"])
        self.assertIn("+    return increase_renderer(x)", use["11"]["patch"])
        withdrawn = jobs[7]["outputs"]
        self.assertIn("+    return x if", withdrawn["11"]["patch"])
        self.assertIn("+    return increase_importer(x)", withdrawn["25"]["patch"])
        self.assertEqual(withdrawn["33"]["patch"], withdrawn["11"]["patch"])
        self.assertIn(["With hint", "Failed"], withdrawn["32"]["facts"])
        self.assertIn(["Without hint", "Passed"], withdrawn["32"]["facts"])
