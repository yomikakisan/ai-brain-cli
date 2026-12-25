"""One-hop, read-only related knowledge discovery in a disposable vault."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import test_slim as fixture
from brain.entry import dump_text, parse_text
from test_brain import snapshot


class NetworkTest(TestCase):
    setUp = fixture.SlimTest.setUp
    tearDown = fixture.SlimTest.tearDown
    write = fixture.SlimTest.write
    call = fixture.SlimTest.call
    note = fixture.SlimTest.note
    slim = fixture.SlimTest.slim

    def network(self, ident, project="demo", *args, success=True):
        return self.call("network", ident, "--project", project, *args, success=success)

    def links(self, ident, *related):
        [path] = list(self.root.rglob(ident + ".md"))
        meta, body = parse_text(path.read_text(encoding="utf8"))
        meta["related"] = list(related)
        path.write_text(dump_text(meta, body), encoding="utf8")

    def rows(self, output):
        return [line for line in output.splitlines() if line.startswith(("→ ", "← ", "↔ "))]

    def test_direct_and_reverse_links_are_deduplicated_without_recursion(self):
        a, b, c, d, e = (self.note(name) for name in ("Target", "Both", "Outgoing", "Two hops", "Incoming"))
        self.links(a, b, b, c, a)
        self.links(b, a, d)
        self.links(e, a)
        self.slim("demo", "--add", a, "--apply")
        self.call("loop", "begin", "--project", "demo", "--task", "work", "--goal", "Test network")
        before = snapshot(self.root)
        out = self.network(a)
        rows = self.rows(out)
        self.assertEqual(len(rows), 3, out)
        self.assertTrue(rows[0].startswith("↔ " + b + " | Both"), out)
        self.assertTrue(rows[1].startswith("→ " + c + " | Outgoing"), out)
        self.assertTrue(rows[2].startswith("← " + e + " | Incoming"), out)
        self.assertNotIn(d, out)
        self.assertNotIn("Two hops", out)
        self.assertNotIn("→ " + a, out)
        self.assertEqual(before, snapshot(self.root))

    def test_out_of_scope_candidate_archived_and_missing_are_unavailable(self):
        a = self.note("Target")
        shared = self.note("Shared", "null")
        private = self.note("Other project secret title", "other")
        unpublished = self.note("Unreviewed title", approve=False)
        archived = self.note("Archived title")
        self.links(private, a)
        self.links(unpublished, a)
        self.links(archived, a)
        self.slim("demo", "--archive", archived, "--reason", "Old", "--apply")
        missing = "lesson-20260101-codex-zzzzzz"
        self.links(a, private, unpublished, archived, missing, shared)
        before = snapshot(self.root)
        out = self.network(a)
        rows = self.rows(out)
        self.assertEqual(len(rows), 5, out)
        self.assertTrue(rows[0].startswith("→ " + shared + " | Shared"), out)
        for ident in (private, unpublished, archived, missing):
            self.assertIn("→ " + ident + " | 参照不可", rows)
        for title in ("Other project secret title", "Unreviewed title", "Archived title"):
            self.assertNotIn(title, out)
        self.assertEqual(before, snapshot(self.root))

    def test_unapproved_hypotheses_handoffs_and_invalid_targets_are_excluded(self):
        a = self.note("Target")
        hypothesis = self.note("Hypothesis title", evidence="hypothesis")
        self.call("handoff", "--project", "demo", "--agent", "codex", "--to", "claude-code",
                  "--title", "Handoff title", "--done", "Done", "--next", "Next", "--checks", "Checked", "--no-git")
        [handoff] = (self.root/"inbox").glob("*.md")
        self.call("promote", handoff.stem)
        self.links(a, hypothesis, handoff.stem)
        self.links(hypothesis, a)
        self.links(handoff.stem, a)
        before = snapshot(self.root)
        out = self.network(a)
        self.assertEqual(self.rows(out), ["→ " + hypothesis + " | 参照不可", "→ " + handoff.stem + " | 参照不可"])
        for ident in (hypothesis, handoff.stem, "lesson-20260101-codex-zzzzzz"):
            denied = self.network(ident, success=False)
            self.assertIn("参照不可", denied)
        self.assertNotIn("Hypothesis title", out)
        self.assertNotIn("Handoff title", out)
        self.assertEqual(before, snapshot(self.root))

    def test_limit_defaults_to_five_and_can_only_reduce_rows(self):
        a = self.note("Target")
        related = [self.note(f"Lesson {i}") for i in range(6)]
        missing = "lesson-20260101-codex-zzzzzz"
        self.links(a, missing, *related)
        before = snapshot(self.root)
        out = self.network(a)
        self.assertEqual(len(self.rows(out)), 5)
        self.assertIn("表示 5/7", out)
        self.assertEqual([row.split()[1] for row in self.rows(out)], related[:5])
        self.assertEqual(len(self.rows(self.network(a, "demo", "--limit", "2"))), 2)
        for limit in ("0", "6", "-1"):
            self.assertIn("limit", self.network(a, "demo", "--limit", limit, success=False))
        self.assertEqual(before, snapshot(self.root))

    def test_common_scope_does_not_show_project_links_or_reverse_metadata(self):
        shared = self.note("Shared target", "null")
        other_shared = self.note("Shared related", "null")
        own = self.note("Local title", "demo")
        elsewhere = self.note("Other title", "other")
        self.links(shared, other_shared, own)
        self.links(elsewhere, shared)
        before = snapshot(self.root)
        common = self.network(shared, "common")
        self.assertIn("→ " + other_shared + " | Shared related", common)
        self.assertIn("→ " + own + " | 参照不可", common)
        self.assertNotIn("Local title", common)
        self.assertNotIn(elsewhere, common)
        self.assertIn("参照不可", self.network(own, "common", success=False))
        self.assertIn("Local title", self.network(shared, "demo"))
        self.assertEqual(before, snapshot(self.root))

    def test_duplicate_and_corrupt_ids_do_not_expose_arbitrary_titles(self):
        a, duplicate, corrupt = (self.note(name) for name in ("Target", "Duplicate title", "Corrupt title"))
        self.links(a, duplicate, corrupt)
        [dup_path] = list(self.root.rglob(duplicate + ".md"))
        (self.root/"inbox"/(duplicate + ".md")).write_bytes(dup_path.read_bytes())
        [bad_path] = list(self.root.rglob(corrupt + ".md"))
        bad_path.write_text("---\ninvalid", encoding="utf8")
        before = snapshot(self.root)
        out = self.network(a)
        self.assertIn("→ " + duplicate + " | 参照不可", out)
        self.assertIn("→ " + corrupt + " | 参照不可", out)
        self.assertNotIn("Duplicate title", out)
        self.assertIn("参照不可", self.network(duplicate, success=False))
        self.assertEqual(before, snapshot(self.root))

    def test_malformed_metadata_does_not_abort_remaining_links(self):
        a, malformed, usable = (self.note(name) for name in ("Target", "Invalid title", "Usable"))
        [path] = list(self.root.rglob(malformed + ".md"))
        meta, body = parse_text(path.read_text(encoding="utf8"))
        meta["type"] = ["not-a-type"]
        path.write_text(dump_text(meta, body), encoding="utf8")
        # The current schema's match() accepts a final newline; network must
        # not output a malformed multi-line ID as a link.
        self.links(a, malformed, usable, usable + "\n")
        before = snapshot(self.root)
        out = self.network(a)
        self.assertIn("→ " + usable + " | Usable", out)
        self.assertIn("→ " + malformed + " | 参照不可", out)
        self.assertEqual(len(self.rows(out)), 2)
        self.assertNotIn("Invalid title", out)
        self.assertEqual(before, snapshot(self.root))

    def test_network_skips_symlink_before_reading_and_has_no_writes(self):
        a = self.note("Target")
        outside = self.note("Symlinked title")
        [original] = list(self.root.rglob(outside + ".md"))
        moved = self.root/"templates"/original.name
        moved.write_bytes(original.read_bytes())
        original.unlink()
        try:
            original.symlink_to(moved)
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks unavailable")
        self.links(a, outside)
        before = snapshot(self.root)
        real_read = Path.read_text
        def guard(path, *args, **kwargs):
            if path == original:
                raise AssertionError("Linked file must not be read")
            return real_read(path, *args, **kwargs)
        with patch.object(Path, "read_text", guard):
            out = self.network(a)
        self.assertIn("→ " + outside + " | 参照不可", out)
        self.assertNotIn("Symlinked title", out)
        self.assertEqual(before, snapshot(self.root))

    def test_empty_network_and_bad_arguments_do_not_create_state(self):
        a = self.note("Target")
        before = snapshot(self.root)
        out = self.network(a)
        self.assertIn("関連知見なし", out)
        self.assertIn("Invalid entry ID", self.network("../escape", success=False))
        self.assertIn("Invalid project slug", self.network(a, "../escape", success=False))
        self.assertEqual(before, snapshot(self.root))
