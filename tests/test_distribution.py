"""Keep the source distribution usable without credentials or installed dependencies."""

import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class DistributionTests(unittest.TestCase):
    def test_workbench_and_installed_entry_point(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
        self.assertEqual(project["name"], "encore-harness")
        self.assertEqual(project["scripts"], {"encore-harness": "encore_harness.unified:main"})
        self.assertTrue((ROOT / "Open Encore Harness.command").is_file())
        self.assertTrue((ROOT / "encore_harness/engine/release.json").is_file())
        for name in ("README.md", "README.zh-CN.md"):
            guide = (ROOT / name).read_text(encoding="utf8")
            self.assertIn('sh "Open Encore Harness.command" --replay', guide)
            self.assertIn(".venv/bin/encore-harness ", guide)

    def test_run_directory_override_takes_priority(self):
        with tempfile.TemporaryDirectory() as folder:
            env = {
                "HOME": folder,
                "PATH": os.defpath,
                "EVO_RUN_DIR": str(Path(folder) / "prior"),
            }
            for name in ("prior", "active"):
                if name == "active":
                    env["ENCORE_HARNESS_RUN_DIR"] = str(Path(folder) / name)
                output = subprocess.check_output(
                    [
                        sys.executable,
                        "-B",
                        "-S",
                        "-c",
                        "from encore_harness.engine.core import ROOT; print(ROOT)",
                    ],
                    env=env,
                    cwd=ROOT,
                    text=True,
                    timeout=10,
                )
                self.assertEqual(output.strip(), str(Path(folder) / name))

    def test_public_replays_use_the_standard_library_and_leave_no_history(self):
        demos = [
            ("scripts.replay_navigation",),
            ("scripts.replay_decision",),
            ("scripts.replay_learning",),
            ("scripts.replay_budget",),
            *(("scripts.example", case) for case in ("fix", "feature", "miss")),
        ]
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            for demo in demos:
                with self.subTest(demo=demo):
                    result = subprocess.run(
                        [sys.executable, "-B", "-S", "-m", *demo],
                        cwd=ROOT,
                        env={"HOME": folder, "PATH": os.defpath, "EVO_RUN_DIR": str(home / "runs")},
                        capture_output=True,
                        text=True,
                        timeout=15,
                        check=False,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue(result.stdout.strip())
                    self.assertTrue(result.stdout.isascii())
                    self.assertFalse((home / "runs").exists())

    def test_english_source_and_example_data(self):
        # Check decoded JSON as well as the file itself. Allow punctuation in task titles.
        for folder in ("encore_harness", "scripts", "tests", "examples"):
            for path in (ROOT / folder).rglob("*"):
                if path.suffix not in {".py", ".json"} and path.name != "Dockerfile":
                    continue
                with self.subTest(path=path.relative_to(ROOT)):
                    text = path.read_text(encoding="utf8")
                    if path.suffix == ".json":
                        text = json.dumps(json.loads(text), ensure_ascii=False)
                    unexpected = {c for c in text if c.isalpha() and not c.isascii()}
                    self.assertFalse(unexpected, unexpected)
