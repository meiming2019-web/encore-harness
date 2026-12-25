"""Check the language catalog bundled with the online and offline monitor."""

import json
import re
import unittest
from importlib.resources import files


class MonitorLocaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ui = files("encore_harness").joinpath("ui")
        cls.page = cls.ui.joinpath("index.html").read_text(encoding="utf-8")
        block = cls.page.split('<script id="locale-zh-CN" type="application/json">', 1)[1]
        cls.catalog = json.loads(block.split("</script>", 1)[0])

    def test_language_choices_are_non_submit_controls(self):
        for lang in ("en", "zh-CN"):
            self.assertIn(f'<button type="button" lang="{lang}" data-lang="{lang}"', self.page)
        for role in ("Agent Loop", "Adaptive Harness", "Task check", "Guidance", "Learn"):
            self.assertTrue(self.catalog[role])
            self.assertNotEqual(role, self.catalog[role])

    def test_translations_preserve_interpolation_fields(self):
        for source, translation in self.catalog.items():
            with self.subTest(label=source):
                self.assertEqual(
                    sorted(re.findall(r"\{\d+\}", source)),
                    sorted(re.findall(r"\{\d+\}", translation)),
                )

    def test_recorded_event_titles_have_translations(self):
        records = json.loads(self.ui.joinpath("replay.json").read_text(encoding="utf-8"))
        single = json.loads(self.ui.joinpath("check-example.json").read_text(encoding="utf-8"))
        for run in [single, records["store"], *records["jobs"]]:
            for event in run["events"]:
                self.assertIn(event["title"], self.catalog)
