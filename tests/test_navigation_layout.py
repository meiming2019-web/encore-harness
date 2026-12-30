"""A moved implementation can invalidate a recommendation before model use."""

import json
import unittest
from types import SimpleNamespace

from encore_harness import navigation_layout as layout
from encore_harness.engine.core import digest


class LayoutTests(unittest.TestCase):
    source = b"class Basket:\n    def price(self): return 7\n\ndef add(): return 1\n"
    changed = source.replace(b"7", b"8")
    path = "shop.py"
    bucket = "repository/version"

    def remember(self, state, old, new, signal="reproduced_and_fixed", outcome="recorded"):
        event = dict(navigation=dict(verification=signal, outcome=outcome))
        trace = dict(changes={self.path: new.decode()})
        layout.remember(state, event, {self.path: old}, trace, self.bucket)
        return event.get("layout_update")

    def test_stores_only_hashed_qualified_names_after_verified_edits(self):
        state = {}
        self.assertIsNone(self.remember(state, self.source, self.changed, "still_failing"))
        self.assertIsNone(self.remember(state, self.source, self.changed, outcome="uninformative"))
        self.assertFalse(state)
        edits = self.remember(state, self.source, self.changed)
        self.assertTrue(layout.valid_update(edits))
        mark = edits[digest(self.path)]
        self.assertEqual(set(mark["edited"]), {digest("Basket"), digest("Basket.price")})
        for text in ("shop.py", "Basket", "price", "return"):
            self.assertNotIn(text, json.dumps(edits))
        self.assertFalse(layout.valid_update({self.path: mark}))
        self.assertFalse(layout.valid(dict(mark, edited=[digest("unseen")])))
        self.assertFalse(layout.valid(dict(mark, body=self.source)))

    def test_unrelated_edits_preserve_earlier_method_but_ignore_tests(self):
        state = {}
        old = self.remember(state, self.source, self.changed)[digest(self.path)]
        latest = self.changed.replace(b"1", b"2")
        mark = self.remember(state, self.changed, latest)[digest(self.path)]
        self.assertNotIn(digest("add"), old["edited"])
        self.assertIn(digest("Basket.price"), mark["edited"])
        files = {self.path: b"def add(): return 2\n", "tests/test_shop.py": self.source}
        self.assertEqual(layout.check(files, self.path, mark), "retained")
        files["elsewhere.py"] = b"class Other:\n    def price(self): return 1"
        self.assertEqual(layout.check(files, self.path, mark), "retained")
        files["impl.py"] = self.changed
        self.assertEqual(layout.check(files, self.path, mark), "moved_declaration")
        current = self.remember(state, files[self.path], b"def add(): return 3")[digest(self.path)]
        self.assertEqual(current["edited"], [digest("add")])

    def test_comments_and_added_functions_are_not_evidence_of_a_move(self):
        new = b"# extra line\n" + self.source + b"\ndef new(): return None"
        mark = layout.anchor(self.source, new)
        self.assertEqual(mark["edited"], [])
        self.assertNotIn(digest("new"), mark["symbols"])
        self.assertEqual(layout.check({self.path: self.source}, self.path, mark), "retained")
        self.assertEqual(layout.check({}, self.path, mark), "missing_file")
        for raw in (b"def invalid(", b"\xff"):
            self.assertIsNone(layout.anchor(raw, new))
            self.assertEqual(layout.check({self.path: raw}, self.path, mark), "unreadable")
        self.assertEqual(
            layout.check({self.path: b"from impl import Basket"}, self.path, mark), "replaced_file"
        )

    def test_only_follow_one_local_reexport_with_corroborating_declarations(self):
        state = {}
        self.remember(state, self.source, self.changed)
        target = "impl.py"
        old = dict(path=self.path)
        new = dict(path=target)
        nav = SimpleNamespace(rows=[dict(path="tests/test_shop.py"), new, old])
        facade = b'"""Public API."""\nfrom .impl import Basket\n__all__ = ["Basket"]'
        nav.files = {self.path: facade, target: self.changed}
        nav.queue = [old, *nav.rows[:2]]
        self.assertTrue(layout.redirect(state, self.bucket, nav))
        self.assertEqual(nav.queue, [new, nav.rows[0]])
        self.assertEqual(nav.redirected_from, self.path)
        for src in (
            b"from other import Basket",
            b"from .impl import *",
            b"from .impl import Cart as Basket",
            b"from .impl import Basket\nfrom .alt import add",
            b"from .impl import Other",
            b"from .impl import Basket\nprint(Basket)",
        ):
            nav.queue = [old, new]
            nav.files[self.path] = src
            self.assertFalse(layout.redirect(state, self.bucket, nav))
            self.assertEqual(nav.queue, [old, new])
        nav.files = {self.path: facade, target: b"class Cart: pass"}
        self.assertFalse(layout.redirect(state, self.bucket, nav))
        nav.files = {self.path: facade, target: self.changed, "impl/__init__.py": b""}
        self.assertFalse(layout.redirect(state, self.bucket, nav))
        nav.files = {self.path: facade, target: self.changed}
        nav.rows = [old]
        self.assertFalse(layout.redirect(state, self.bucket, nav))

    def test_split_module_and_stale_destination_are_not_simple_moves(self):
        state = {}
        self.remember(state, self.source, self.changed)
        old, new = dict(path=self.path), dict(path="impl.py")
        nav = SimpleNamespace(
            rows=[dict(path="test_shop.py"), old, new],
            queue=[old, new],
            files={
                self.path: b"from .impl import add",
                "impl.py": b"def add(): return 2",
                "moved.py": self.changed,
            },
        )
        self.assertFalse(layout.redirect(state, self.bucket, nav))
        nav.files.pop("moved.py")
        # A deleted Basket leaves only an unrelated, unedited helper.
        self.assertFalse(layout.redirect(state, self.bucket, nav))
        self.assertEqual(nav.queue, [old, new])
        nav.files[self.path] = b"from .impl import Basket"
        nav.files["impl.py"] = self.changed
        state["navigation_layout"][self.bucket][digest("impl.py")] = layout.anchor(
            b"def other(): return 1", b"def other(): return 2"
        )
        self.assertFalse(layout.redirect(state, self.bucket, nav))
