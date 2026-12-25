"""Verify proxy selection without reading user settings or accessing any network."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from encore_harness.github_network import local_proxy

URL = "https://github.com/example/project.git"


class GithubNetwork(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home)}, clear=True))

    def route(self):
        return local_proxy("github.com", git_url=URL)

    def test_available_loopback_routes_and_opt_out(self):
        for endpoint, expected in [
            ("http://127.0.0.1:7302", ("127.0.0.1", 7302)),
            ("http://localhost:8999/", ("127.0.0.1", 8999)),
            ("http://[::1]:9090", ("::1", 9090)),
        ]:
            with patch.dict(os.environ, https_proxy=endpoint):
                self.assertEqual(self.route(), expected)
                for hosts in ["*", "github.com", ".github.com", "other.example,github.com:443"]:
                    with patch.dict(os.environ, NO_PROXY=hosts):
                        self.assertIsNone(self.route())

    def test_never_forward_credentials_or_arbitrary_proxy_endpoints(self):
        for endpoint in [
            "http://localhost:65536",
            "http://127.0.0.1:1/secret",
            "http://127.0.0.1:0",
            "http://user:pass@localhost:8080",
            "http://localhost.other.example:8999",
            "http://localhost:9000?token=secret",
            "http://192.0.2.3:8000",
            "file:///path",
            "http://localhost:8080\n",
        ]:
            with patch.dict(os.environ, HTTPS_PROXY=endpoint):
                self.assertIsNone(self.route())

    def test_shell_without_proxy_uses_specific_git_setting_only(self):
        self.assertIsNone(self.route())
        (self.home / ".gitconfig").write_text(
            '[http "https://github.com/example/"]\n\tproxy = http://127.0.0.1:9999\n'
            '[url "https://elsewhere.example"]\n\tinsteadOf = https://github.com\n'
            "[include]\n\tpath = ignore-me\n"
        )
        (self.home / "ignore-me").write_text("[http]\n\tproxy = http://127.0.0.1:8000\n")
        self.assertEqual(self.route(), ("127.0.0.1", 9999))
        self.assertIsNone(local_proxy("github.com", git_url="https://github.com/other/repo.git"))
        self.assertIsNone(local_proxy("api.github.com"))
        with patch.dict(os.environ, https_proxy="http://127.0.0.1:8888"):
            self.assertEqual(self.route(), ("127.0.0.1", 8888))
        with patch.dict(os.environ, no_proxy="github.com"):
            self.assertIsNone(self.route())
