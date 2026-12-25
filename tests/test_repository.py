"""The native picker is mocked. Git reads real, disposable, committed trees."""

import os
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from encore_harness import repository


class Repository(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.repo = self.root / "local project"
        self.repo.mkdir()
        self.git("init", "-q", "--template=", "-b", "feature/start")

    def git(self, *args):
        return subprocess.check_output(
            [
                "git",
                "-c",
                "user.name=Encore Harness",
                "-c",
                "user.email=test@example.invalid",
                *args,
            ],
            cwd=self.repo,
            env={"PATH": os.defpath, "HOME": str(self.root), "GIT_CONFIG_NOSYSTEM": "1"},
            stderr=subprocess.PIPE,
            text=True,
        ).strip()

    def commit(self):
        self.git("add", "--all")
        self.git("commit", "-qm", "Example")
        return self.git("rev-parse", "HEAD")

    def test_report_only_committed_metadata(self):
        (self.repo / "main.py").write_text("private_value = 42")
        (self.repo / "package").mkdir()
        (self.repo / "package/a.py").write_text("value = 2")
        head = self.commit()
        (self.repo / "main.py").unlink()
        (self.repo / "untracked.py").touch()
        (self.repo / "second.py").touch()
        with patch.dict(os.environ, GIT_DIR="/invalid", GIT_WORK_TREE="/other", PATH="/invalid"):
            self.assertEqual(
                repository.inspect_repo(self.repo),
                dict(name=self.repo.name, commit=head, branch="feature/start", python_files=2),
            )
        self.git("checkout", "--detach", "-q", head)
        self.assertEqual(repository.inspect_repo(self.repo)["branch"], "Detached HEAD")

    def test_invalid_selection_never_echoes_paths(self):
        for path in (self.root, self.root / "missing", self.repo, self.repo / ".git"):
            with self.subTest(path=path), self.assertRaises(ValueError) as error:
                repository.inspect_repo(path)
            self.assertNotIn(str(path), str(error.exception))
            self.assertNotIn(".git", str(error.exception))
        (self.repo / "src").mkdir()
        (self.repo / "src/app.py").touch()
        self.commit()
        with self.assertRaises(ValueError):
            repository.inspect_repo(self.repo / "src")

    def test_skip_unavailable_paths_symlinks_and_oversized_blobs(self):
        (self.repo / "image.png").write_bytes(b"\0")
        (self.repo / "link.py").symlink_to("image.png")
        (self.repo / "large.py").write_bytes(b" " * 2_000_001)
        for folder in ("dist", "build", "benchmarks", "vendor", ".hidden", "venv"):
            (self.repo / folder).mkdir()
            (self.repo / folder / "module.py").touch()
        self.commit()
        with self.assertRaisesRegex(ValueError, "source"):
            repository.inspect_repo(self.repo)
        (self.repo / "real.py").touch()
        self.commit()
        self.assertEqual(repository.inspect_repo(self.repo)["python_files"], 1)

    def test_committed_sources_and_docs_can_stand_alone(self):
        (self.repo / "docs").mkdir()
        (self.repo / "docs/guide.md").write_bytes(b"# Getting started\n")
        self.commit()
        self.assertEqual(repository.inspect_repo(self.repo)["source_files"], 1)
        (self.repo / "server.ts").write_bytes(b"export const port = 80;\n")
        head = self.commit()
        result = repository.inspect_repo(self.repo)
        self.assertEqual((result["python_files"], result["source_files"]), (0, 2))
        (self.repo / "server.ts").write_bytes(b"uncommitted")
        self.assertEqual(
            repository.snapshot(self.repo),
            (
                head,
                {
                    "docs/guide.md": b"# Getting started\n",
                    "server.ts": b"export const port = 80;\n",
                },
            ),
        )

    def test_snapshot_omits_secrets_binary_and_build_outputs(self):
        (self.repo / "main.go").write_bytes(b"package main\n")
        (self.repo / "config.js").write_bytes(b"const password = 'sensitive'")
        (self.repo / "raw.go").write_bytes(b"\0")
        (self.repo / "other.go").write_bytes(b"\xff")
        (self.repo / "build").mkdir()
        (self.repo / "build/generated.js").write_bytes(b"ignored")
        self.commit()
        self.assertEqual(repository.snapshot(self.repo)[1], {"main.go": b"package main\n"})


@patch.object(repository.sys, "platform", "darwin")
@patch.object(repository.subprocess, "run")
class FolderPicker(unittest.TestCase):
    def test_select_and_cancel(self, run):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        folder = root / "a 'quoted' folder"
        folder.mkdir()
        run.return_value.stdout = str(folder) + "/\n"
        self.assertEqual(repository.choose_repo(), folder)
        self.assertEqual(run.call_args.args[0][:2], ["/usr/bin/osascript", "-e"])
        self.assertNotIn(str(folder), run.call_args.args[0][-1])
        self.assertGreater(run.call_args.kwargs["timeout"], 0)
        run.return_value.stdout = "\n"
        self.assertIsNone(repository.choose_repo())

    def test_invalid_or_unavailable_picker(self, run):
        for output in ("relative\n", "/invalid/location/missing\n", "/tmp/\n/\n"):
            run.return_value.stdout = output
            with self.assertRaises(ValueError):
                repository.choose_repo()
        for err in (subprocess.TimeoutExpired("private", 120), OSError("private")):
            run.side_effect = err
            with self.assertRaises(ValueError) as error:
                repository.choose_repo()
            self.assertNotIn("private", str(error.exception))

    def test_pick_only_on_mac(self, run):
        with (
            patch.object(repository.sys, "platform", "linux"),
            self.assertRaisesRegex(ValueError, "macOS"),
        ):
            repository.choose_repo()
        run.assert_not_called()
