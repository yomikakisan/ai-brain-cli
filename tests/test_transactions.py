"""Failure injection against the public CLI, using only disposable vaults."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import json

import test_brain as fixture
from test_brain import run, snapshot


class RecoveryTest(TestCase):
    setUp = fixture.BrainTest.setUp
    tearDown = fixture.BrainTest.tearDown
    write = fixture.BrainTest.write
    add_draft = fixture.BrainTest.add_draft
    inbox_ids = fixture.BrainTest.inbox_ids
    def test_promote_interruption_can_be_rolled_back(self):
        code, out = self.add_draft()
        self.assertEqual(code, 0, out)
        [ident] = self.inbox_ids()
        src = self.root / "inbox" / (ident + ".md")
        before = snapshot(self.root)
        unlink = Path.unlink

        def interrupted(path, *args, **kwargs):
            if path == src:
                raise KeyboardInterrupt("interrupted before removing candidate")
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                run(self.root, "promote", ident)
        self.assertTrue((self.root / ".brain-transaction.json").is_file())
        self.assertNotEqual(run(self.root, "validate")[0], 0)
        self.assertEqual(run(self.root, "recover", "--rollback", "--dry-run")[0], 0)
        self.assertEqual(run(self.root, "recover", "--rollback")[0], 0)
        self.assertEqual(snapshot(self.root), before)

    def test_skill_failure_rolls_back_promotion(self):
        code, out = self.add_draft()
        self.assertEqual(code, 0, out)
        [ident] = self.inbox_ids()
        before = snapshot(self.root)
        replace = Path.replace

        def failed(path, dest):
            if Path(dest).name == "references.md":
                raise OSError("simulated skill update failure")
            return replace(path, dest)

        with patch.object(Path, "replace", failed):
            code, out = run(self.root, "promote", ident, "--skill", "review")
        self.assertNotEqual(code, 0, out)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(run(self.root, "promote", ident, "--skill", "review")[0], 0)
        self.assertEqual(run(self.root, "validate")[0], 0)


    def test_recovery_conflict_preserves_user_edit_and_journal(self):
        self.assertEqual(self.add_draft()[0], 0)
        [ident] = self.inbox_ids()
        src = self.root / "inbox" / (ident + ".md")
        unlink = Path.unlink

        def interrupted(path, *args, **kwargs):
            if path == src:
                raise KeyboardInterrupt
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                run(self.root, "promote", ident)
        src.write_bytes(src.read_bytes() + b"user edit")
        before = snapshot(self.root)
        code, out = run(self.root, "recover", "--rollback")
        self.assertNotEqual(code, 0, out)
        self.assertIn("Recovery conflict", out)
        self.assertEqual(snapshot(self.root), before)

    def test_forged_paths_and_symlinks_refused(self):
        journal = self.root / ".brain-transaction.json"
        journal.write_text(json.dumps([{"path": "../out.md", "old": None, "new": None}]))
        before = snapshot(self.root)
        code, out = run(self.root, "recover", "--rollback")
        self.assertNotEqual(code, 0, out)
        self.assertEqual(snapshot(self.root), before)
        journal.unlink()
        self.assertEqual(self.add_draft()[0], 0)
        [ident] = self.inbox_ids()
        dest = self.root / "lessons" / "success" / (ident + ".md")
        outside = self.tmp / "outside.md"
        outside.write_text("untouched")
        dest.symlink_to(outside)
        before = snapshot(self.root)
        code, out = run(self.root, "promote", ident)
        self.assertNotEqual(code, 0, out)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(outside.read_text(encoding="utf-8"), "untouched")

    def test_interrupted_skill_sync_can_be_rolled_back(self):
        self.assertEqual(self.add_draft()[0], 0)
        [ident] = self.inbox_ids()
        self.assertEqual(run(self.root, "promote", ident)[0], 0)
        note = self.root / "lessons" / "success" / (ident + ".md")
        note.write_text(note.read_text(encoding="utf-8").replace("tags:\n", "tags:\n- skill=review\n"), encoding="utf-8")
        before = snapshot(self.root)
        replace = Path.replace

        def interrupted(path, dest):
            if Path(dest).name == "references.md":
                raise KeyboardInterrupt
            return replace(path, dest)

        with patch.object(Path, "replace", interrupted):
            with self.assertRaises(KeyboardInterrupt):
                run(self.root, "skills", "sync")
        self.assertNotEqual(run(self.root, "validate")[0], 0)
        self.assertEqual(run(self.root, "recover", "--rollback")[0], 0)
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(run(self.root, "skills", "sync")[0], 0)
        self.assertEqual(run(self.root, "validate")[0], 0)
