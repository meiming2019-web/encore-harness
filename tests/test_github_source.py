"""Check public GitHub imports without opening a socket or invoking Git."""

import os
import signal
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from encore_harness import github_source as source

URL = "https://github.com/Example-Org/sample_python.3"


class PublicURL(unittest.TestCase):
    def test_normalize_repository_root_only(self):
        for suffix in ("", "/", ".git", ".git/"):
            self.assertEqual(source.canonical_url(URL + suffix), URL)
        self.assertEqual(
            source.canonical_url("HTTPS://GITHUB.COM/a/.github"), "https://github.com/a/.github"
        )

    def test_reject_untrusted_locations_and_non_repository_routes(self):
        for url in (
            None,
            1,
            [],
            "",
            "/local/repo",
            "git@github.com:owner/repo",
            "http://github.com/owner/repo",
            "https://github.com.example.org/owner/repo",
            "https://github.com:443/owner/repo",
            "https://private@github.com/owner/repo",
            "https://github.com@other.example/owner/repo",
            "https://github.com//repo",
            "https://github.com/owner",
            "https://github.com/-a/b",
            "https://github.com/a/..",
            "https://github.com/a/.git",
            "https://github.com/a/b.git.git",
            "https://github.com/a/../b",
            "https://github.com/a/%2e%2e",
            "https://github.com/a/b%2f..",
            "https://github.com/a/b\\c",
            URL + "//",
            URL + "/tree/main",
            URL + "/issues/1",
            URL + "?token=private",
            URL + "#readme",
            URL + "\n",
            URL + "\x00",
            URL + " ",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError) as error:
                source.canonical_url(url)
            self.assertNotIn("private", str(error.exception))


class PublicImport(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.target = self.root / "repository"
        self.sizes = b"700\n-\n812\n"
        self.spawn = self.enterContext(patch.object(subprocess, "Popen", side_effect=self.process))
        self.kill = self.enterContext(patch.object(source.os, "killpg"))

    def process(self, argv, *, stdout, **kwargs):
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.wait.return_value = 0
        proc.poll.return_value = 0
        if "ls-tree" in argv:
            stdout.write(self.sizes)
        return proc

    def test_anonymous_shallow_clone_and_all_blob_metadata(self):
        with patch.dict(
            os.environ,
            HOME="/other",
            GIT_CONFIG_COUNT="1",
            GIT_ASKPASS="private",
            HTTPS_PROXY="private",
            DEEPSEEK_API_KEY="private",
        ):
            self.assertIsNone(source.fetch(URL + ".git/", self.target))
        clone, check = self.spawn.call_args_list
        command = clone.args[0]
        self.assertEqual(command[-3:], ["--", URL + ".git", str(self.target)])
        for option in (
            "clone",
            "credential.helper=",
            "http.followRedirects=false",
            "core.hooksPath=/dev/null",
            "--depth=1",
            "--single-branch",
            "--no-checkout",
            "--no-tags",
            "--no-recurse-submodules",
            "--template=",
        ):
            self.assertIn(option, command)
        self.assertIn("ls-tree", check.args[0])
        self.assertIn("--format=%(objectsize)", check.args[0])
        for call in (clone, check):
            cfg = call.kwargs
            self.assertEqual(cfg["stdin"], subprocess.DEVNULL)
            self.assertTrue(cfg["stderr"].closed)
            self.assertTrue(cfg["start_new_session"])
            self.assertNotIn("private", cfg["env"].values())
            self.assertNotIn("GIT_CONFIG_COUNT", cfg["env"])
            self.assertEqual(cfg["env"]["HOME"], str(self.root))
            self.assertEqual(cfg["env"]["GIT_CONFIG_GLOBAL"], os.devnull)
            self.assertEqual(cfg["env"]["GIT_CONFIG_NOSYSTEM"], "1")
            self.assertEqual(cfg["env"]["GIT_TERMINAL_PROMPT"], "0")
            self.assertEqual(cfg["env"]["GIT_ALLOW_PROTOCOL"], "https")

    def test_proxy_propagation_is_limited_to_the_anonymous_download(self):
        with patch.dict(
            os.environ,
            HTTPS_PROXY="http://127.0.0.1:9000",
            GIT_ASKPASS="private",
            DEEPSEEK_API_KEY="private",
            GIT_SSL_NO_VERIFY="1",
        ):
            source.fetch(URL, self.target)
        clone, inspect = self.spawn.call_args_list
        env = clone.kwargs["env"]
        self.assertEqual(env["https_proxy"], "http://127.0.0.1:9000")
        self.assertNotIn("https_proxy", inspect.kwargs["env"])
        self.assertNotIn("private", env.values())
        self.assertNotIn("GIT_SSL_NO_VERIFY", env)
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], os.devnull)

    def test_only_fixed_network_diagnostics_can_reach_browser(self):
        def failed(argv, *, stderr, **kwargs):
            stderr.write(b"fatal: Could not resolve host: private-hostname")
            proc = MagicMock()
            proc.__enter__.return_value = proc
            proc.wait.return_value = proc.poll.return_value = 128
            return proc

        self.spawn.side_effect = failed
        with self.assertRaisesRegex(source.DownloadError, "could not resolve") as exc:
            source.fetch(URL, self.target)
        self.assertNotIn("private-hostname", str(exc.exception))

    def test_invalid_url_or_occupied_destination_never_launches_git(self):
        with self.assertRaises(ValueError):
            source.fetch("https://private@github.com/a/b", self.target)
        self.target.symlink_to(self.root / "absent")
        with self.assertRaises(ValueError):
            source.fetch(URL, self.target)
        self.spawn.assert_not_called()

    def test_failures_do_not_return_private_diagnostics(self):
        self.spawn.side_effect = OSError("sensitive diagnostic")
        with self.assertRaises(ValueError) as error:
            source.fetch(URL, self.target)
        self.assertNotIn("sensitive", str(error.exception))
        self.assertNotIn(str(self.root), str(error.exception))

    def test_private_or_missing_repository_never_reaches_the_tree_inspection(self):
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.wait.return_value = proc.poll.return_value = 128
        self.spawn.side_effect = [proc]
        with self.assertRaisesRegex(ValueError, "public URL"):
            source.fetch(URL, self.target)
        self.assertEqual(self.spawn.call_count, 1)

    def test_pack_size_guard_includes_temporary_packfiles(self):
        with patch.object(source, "_pack_size", return_value=128_000_001):
            with self.assertRaisesRegex(ValueError, "too large"):
                source.fetch(URL, self.target)
        self.assertEqual(self.spawn.call_count, 1)

    def test_uncompressed_preflight_counts_repeated_and_non_python_blobs(self):
        self.sizes = b"50000001\n50000001\n"
        with self.assertRaisesRegex(ValueError, "too large"):
            source.fetch(URL, self.target)
        self.sizes = b"1\n" * 50_001
        with self.assertRaisesRegex(ValueError, "too large"):
            source.fetch(URL, self.target)

    def test_timeout_kills_the_entire_git_process_group(self):
        proc = MagicMock()
        proc.__enter__.return_value = proc
        proc.pid = 12345
        proc.wait.side_effect = subprocess.TimeoutExpired("private", 1)
        proc.poll.return_value = None
        self.spawn.side_effect = [proc]
        with (
            patch.object(source.time, "monotonic", side_effect=[0, 10.1]),
            self.assertRaisesRegex(source.DownloadError, "timed out"),
        ):
            source.fetch(URL, self.target)
        self.kill.assert_called_once_with(12345, signal.SIGKILL)
