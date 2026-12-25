"""Exercise pinned GitHub archives with in-memory HTTPS responses and no external calls."""

import gzip
import io
import json
import os
import socket
import ssl
import tarfile
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from encore_harness import github_archive as source

URL = "https://github.com/Example/Calculator"
SHA = "0123456789abcdef" * 2 + "feedbeef"
ROOT = "Calculator-" + SHA
INFO = dict(full_name="Example/Calculator", private=False, default_branch="release/v1")
REF = dict(ref="refs/heads/release/v1", object=dict(type="commit", sha=SHA))
FILES = {"calc.py": b"def twice(x):\r\n    return x * 2\r\n", "tests/test_calc.py": b"# test\n"}


class Response(io.BytesIO):
    def __init__(self, data, status=200, **headers):
        if isinstance(data, dict):
            data = json.dumps(data).encode()
        super().__init__(data)
        self.status = status
        self.getheader = headers.get


def bundle(entries=None, comment=SHA):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", pax_headers={"comment": comment}) as out:
        directory = tarfile.TarInfo(ROOT + "/")
        directory.type = tarfile.DIRTYPE
        out.addfile(directory)
        if entries is None:
            files = dict(FILES, **{"build/skip.py": b"# excluded", ".hidden.py": b"pass"})
            entries = [(ROOT + "/" + n, data) for n, data in files.items()]
        for name, data in entries:
            item = tarfile.TarInfo(name)
            if isinstance(data, tuple):
                item.type, item.linkname = data
                out.addfile(item)
            else:
                item.size = len(data)
                out.addfile(item, io.BytesIO(data))
    return gzip.compress(buf.getvalue())


class ArchiveImport(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.dest = self.root / "archive"
        self.https = self.enterContext(patch.object(source.http.client, "HTTPSConnection"))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("No commands")))

    def responses(self, *replies):
        clients = []
        for reply in replies:
            conn = MagicMock()
            conn.getresponse.return_value = (
                reply if isinstance(reply, Response) else Response(reply)
            )
            clients.append(conn)
        self.https.side_effect = clients
        return clients

    def test_default_branch_pinned_by_sha_and_no_checkout_or_credentials(self):
        raw = bundle()
        clients = self.responses(INFO, REF, raw)
        with patch.dict(os.environ, HTTPS_PROXY="untrusted", GITHUB_TOKEN="do-not-send"):
            result = source.fetch(URL + ".git/", self.dest)
        self.assertEqual(result, dict(commit=SHA, branch="release/v1", python_files=2))
        self.assertEqual(
            [c.args[0] for c in self.https.call_args_list],
            [
                "api.github.com",
                "api.github.com",
                "codeload.github.com",
            ],
        )
        for conn, path in zip(
            clients,
            [
                "/repos/Example/Calculator",
                "/repos/Example/Calculator/git/ref/heads/release/v1",
                "/Example/Calculator/tar.gz/" + SHA,
            ],
            strict=True,
        ):
            self.assertEqual(conn.request.call_args.args, ("GET", path))
            self.assertNotIn("do-not-send", str(conn.request.call_args))
            self.assertNotIn("Authorization", conn.request.call_args.kwargs["headers"])
            conn.close.assert_called_once()
        self.assertEqual(
            {f.name for f in self.dest.iterdir()}, {"snapshot.tar.gz", "manifest.json"}
        )
        self.assertEqual((self.dest / "snapshot.tar.gz").read_bytes(), raw)
        self.assertEqual(source.read(self.dest, SHA), FILES)
        self.assertEqual(self.https.call_count, 3)

    def test_non_python_snapshot_keeps_source_and_docs_and_omits_secrets(self):
        files = {"src/app.js": b"export const unit = 1;\n", "docs/intro.md": b"# Units\n"}
        raw = bundle(
            [(ROOT + "/" + path, data) for path, data in files.items()]
            + [
                (ROOT + "/dist/app.js", b"compiled"),
                (ROOT + "/secret.ts", b"password = 'sensitive'"),
                (ROOT + "/raw.ts", b"\0"),
            ]
        )
        self.responses(INFO, REF, raw)
        result = source.fetch(URL, self.dest)
        self.assertEqual(result["python_files"], 0)
        self.assertEqual(result["source_files"], 2)
        self.assertEqual(source.read(self.dest, SHA), files)

    def test_tunnel_targets_only_github_and_checks_no_proxy_per_host(self):
        clients = self.responses(INFO, REF, bundle())
        with patch.dict(
            os.environ, HTTPS_PROXY="http://127.0.0.1:9000", NO_PROXY="codeload.github.com"
        ):
            source.fetch(URL, self.dest)
        for i in [0, 1]:
            self.assertEqual(self.https.call_args_list[i].args, ("127.0.0.1", 9000))
            clients[i].set_tunnel.assert_called_once_with("api.github.com", port=443)
        clients[2].set_tunnel.assert_not_called()
        self.assertEqual(self.https.call_args_list[2].args, ("codeload.github.com",))

    def test_invalid_url_cancel_and_existing_target_precede_network(self):
        with self.assertRaises(ValueError):
            source.fetch("https://untrusted.example/github.com/a/b", self.dest)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaisesRegex(ValueError, "cancel"):
            source.fetch(URL, self.dest, cancel=cancel)
        self.dest.symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            source.fetch(URL, self.dest)
        self.https.assert_not_called()

    def test_redirect_auth_and_untrusted_ref_fail_closed(self):
        for replies in (
            [Response(b"private", 302, Location="https://attacker.example")],
            [Response(b"private", 401)],
            [dict(INFO, private=True)],
            [dict(INFO, full_name="other/project")],
            [dict(INFO, default_branch="../branch")],
            [INFO, dict(REF, ref="refs/heads/other")],
            [INFO, dict(REF, object=dict(sha="abcdef", type="commit"))],
            [INFO, REF, Response(b"private", 307, Location="https://other.example")],
            [INFO, REF, Response(b"", **{"Content-Length": "128000001"})],
        ):
            self.responses(*replies)
            with self.assertRaises(ValueError) as exc:
                source.fetch(URL, self.dest)
            self.assertNotIn("private", str(exc.exception))
            self.assertFalse(self.dest.exists())
        self.https.side_effect = OSError("private diagnostic")
        with self.assertRaises(ValueError) as exc:
            source.fetch(URL, self.dest)
        self.assertNotIn("private diagnostic", str(exc.exception))

    def test_bad_archives_are_rejected_before_any_files_are_written(self):
        base = (ROOT + "/a.py", b"value = 1")
        for raw in (
            b"not-gzip",
            gzip.compress(b"not-tar"),
            bundle()[:-4],
            bundle() + bundle(),
            bundle(comment="b" * 40),
            bundle([base, base]),
            bundle([base, (ROOT.lower() + "/a.py", b"pass")]),
            bundle([("other/a.py", b"pass")]),
            bundle([base, (ROOT + "/../outside.py", b"pass")]),
            bundle([base, (ROOT + "/bad\\name.py", b"pass")]),
            bundle([base, ("/a.py", b"pass")]),
            bundle([base, (ROOT + "/shortcut", (tarfile.SYMTYPE, "/tmp/outside"))]),
            bundle([base, (ROOT + "/link", (tarfile.LNKTYPE, ROOT + "/a.py"))]),
            bundle([(ROOT + "/build/skip.py", b"pass")]),
        ):
            self.responses(INFO, REF, raw)
            with self.assertRaises(ValueError):
                source.fetch(URL, self.dest)
            self.assertFalse(self.dest.exists())
        self.assertFalse(list(self.root.iterdir()))

    def test_status_errors_use_only_a_safe_stage_and_category(self):
        for code, headers, category in (
            (401, {}, "not public"),
            (404, {}, "not found"),
            (403, {}, "denied anonymous access"),
            (403, {"X-RateLimit-Remaining": "0"}, "rate limit"),
            (403, {"Retry-After": "sensitive"}, "rate limit"),
            (429, {}, "rate limit"),
            (301, {"Location": "https://sensitive.example"}, "redirected"),
            (503, {}, "server error"),
        ):
            with self.subTest(code=code, category=category):
                response = Response(b"sensitive HTTP body", code, **headers)
                self.responses(INFO, response)
                with self.assertRaises(ValueError) as exc:
                    source.fetch(URL, self.dest)
                message = str(exc.exception)
                self.assertIn("GitHub branch lookup", message)
                self.assertIn(category, message)
                self.assertNotIn("sensitive", message)
                self.assertNotIn("Calculator", message)
                self.assertNotIn("release/v1", message)
        self.responses(dict(INFO, private=True))
        with self.assertRaisesRegex(ValueError, "repository lookup.*not public"):
            source.fetch(URL, self.dest)

    def test_transport_errors_omit_network_and_exception_details(self):
        for exception, category in (
            (socket.gaierror, "DNS"),
            (TimeoutError, "timed out"),
            (ssl.SSLCertVerificationError, "TLS"),
            (ssl.SSLError, "TLS"),
            (ConnectionRefusedError, "unavailable"),
            (source.http.client.HTTPException, "unavailable"),
        ):
            with self.subTest(category=category):
                clients = self.responses(INFO, REF, bundle())
                clients[-1].getresponse.side_effect = exception("sensitive network diagnostic")
                with self.assertRaises(ValueError) as exc:
                    source.fetch(URL, self.dest)
                message = str(exc.exception)
                self.assertIn("GitHub archive download", message)
                self.assertIn(category, message)
                self.assertNotIn("sensitive", message)
                self.assertNotIn(SHA, message)
                self.assertFalse(self.dest.exists())
        self.https.side_effect = socket.gaierror("sensitive host")
        with self.assertRaisesRegex(ValueError, "repository lookup.*DNS"):
            source.fetch(URL, self.dest)

    def test_download_and_expansion_bounds_do_not_require_content_length(self):
        for limit, value in (
            ("_MAX_DOWNLOAD", 42),
            ("_MAX_TAR", 512),
            ("_MAX_FILES", 2),
            ("_MAX_BYTES", 40),
        ):
            self.responses(INFO, REF, bundle())
            with patch.object(source, limit, value), self.assertRaisesRegex(ValueError, "limits"):
                source.fetch(URL, self.dest)
        self.assertFalse(self.dest.exists())

    def test_cancellation_during_download_and_total_deadline(self):
        cancel = threading.Event()
        clients = self.responses(INFO, REF, bundle())
        clients[-1].request.side_effect = lambda *args, **kwargs: cancel.set()
        with self.assertRaisesRegex(ValueError, "cancel"):
            source.fetch(URL, self.dest, cancel=cancel)
        with (
            patch.object(source.time, "monotonic", side_effect=[0, 26]),
            self.assertRaisesRegex(ValueError, "timed out"),
        ):
            source.fetch(URL, self.dest)
        self.assertFalse(self.dest.exists())

    def test_snapshot_must_match_the_commit_and_original_bytes(self):
        self.responses(INFO, REF, bundle())
        source.fetch(URL, self.dest)
        with self.assertRaises(ValueError):
            source.read(self.dest, "f" * 40)
        path = self.dest / "snapshot.tar.gz"
        path.write_bytes(bundle([(ROOT + "/calc.py", b"pass")]))
        with self.assertRaises(ValueError):
            source.read(self.dest, SHA)
        path.symlink_to(path.rename(self.root / "moved"))
        with self.assertRaises(ValueError):
            source.read(self.dest, SHA)
