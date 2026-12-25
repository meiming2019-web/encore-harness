"""Round-trip and boundary checks on first-display text, without network access."""

import unittest

from encore_harness.overlap import PREFIX, compact_overlap, expand

A = "".join(f"component_{i} = compute({i})\n" for i in range(12))
B = "".join(f"    return caf\N{LATIN SMALL LETTER E WITH ACUTE}_{i}\r\n" for i in range(13))


class OverlapTests(unittest.TestCase):
    def project(self, text, history):
        original = history.copy()
        view, refs = compact_overlap(text, history)
        self.assertEqual(original, history)
        self.assertEqual(expand(view, history, refs), text)
        if refs:
            self.assertLess(len(view.encode()), len(text.encode()))
        else:
            self.assertEqual(text, view)
        return view, refs

    def test_overlapping_windows_with_progress_and_changed_line(self):
        text = "exit 0\n" + A + "one new statement\n" + B + "[Harness] Calls left: 3\n"
        prev = [(1, "exit 0\nextra\n" + A + B), (4, "exit 0\n" + B)]
        view, deps = self.project(text, prev)
        self.assertEqual(deps, [1, 4])
        self.assertIn("exit 0\n[[EVO-REF tool 1 lines 3-14 ", view)
        self.assertIn("one new statement\n[[EVO-REF tool 4 lines 2-14 ", view)
        self.assertTrue(view.endswith("[Harness] Calls left: 3\n"))

    def test_no_rewrite_on_ambiguous_or_unprofitable_matches(self):
        for body, history in [
            ("a\nb\n", [(1, "a\nb\n")]),
            (A, [(2, A), (2, B)]),
            (A, [(1, "exit 2\n" + A)]),
            ("exit 1\n" + A, [(1, A)]),
            (A, []),
            (A, [(1, A.replace("\n", "\r\n"))]),
            ("a" * 200, [(1, "a" * 200)]),
            ("[Harness] " + A, [(1, A)]),
        ]:
            with self.subTest(body=body[:20]):
                self.assertEqual(self.project(body, history), (body, []))

    def test_elisions_and_harness_messages_stay_visible(self):
        for marker in (
            "[... omitted; narrow the command to recover ...]",
            "[older output elided; re-read a narrow range if needed]",
            "[unchanged successful result; narrow the next query]",
        ):
            gap = "partial\n" + marker + "\nfragment\n"
            suffix = "[Harness] calls\n" + A
            text = "exit 0\n" + A + gap + A + suffix
            view, keys = self.project(text, [(1, text)])
            self.assertEqual(keys, [1])
            self.assertEqual(view.count(PREFIX), 2)
            self.assertIn(gap, view)
            self.assertTrue(view.endswith(suffix))

    def test_non_ascii_and_trailing_whitespace(self):
        for body in (
            A + B[:-2],
            B,
            A.rstrip() + "  ",
            "   \n" * 1000,
            "Tool output \N{RIGHTWARDS ARROW}\n" * 20,
        ):
            with self.subTest(ending=body[-6:]):
                view, refs = self.project(body, [(1, body)])
                self.assertEqual(refs, [1])
                self.assertEqual(view.endswith("\n"), body.endswith("\n"))

    def test_untrusted_marker_or_nested_source_stays_literal(self):
        known = [(1, A)]
        marker, ids = self.project(A, known)
        self.assertEqual(ids, [1])
        self.assertEqual(self.project(marker + A, known), (marker + A, []))
        self.assertEqual(self.project(A, [(2, marker + A)]), (A, []))
        self.assertEqual(expand(marker, known, []), marker)
        self.assertEqual(self.project(A, [(1, A), (2, marker + A)])[1], [1])

    def test_missing_stale_forged_and_truncated_references_fail_closed(self):
        marker, keys = self.project(A, [(1, A)])
        for view, history, ids in [
            (marker, [], keys),
            (marker, [(1, B)], keys),
            (marker, [(1, A)], [2]),
            (marker, [(1, A)], [1, 2]),
            (marker, [(1, A), (1, A)], keys),
            (marker[:15], [(1, A)], keys),
            (marker.rstrip(), [(1, A)], keys),
            (marker.replace("1-12", "1-99"), [(1, A)], keys),
            (marker, [(1, marker + A)], keys),
        ]:
            with self.subTest(view=view[:23]), self.assertRaises(ValueError):
                expand(view, history, ids)
