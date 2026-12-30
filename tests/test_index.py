"""INDEX.md always lists exactly the approved records, without running brain index."""
import shutil
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

import test_slim
from brain import transaction
from test_brain import LESSON, run, snapshot


class IndexTest(TestCase):
    setUp = test_slim.SlimTest.setUp
    tearDown = test_slim.SlimTest.tearDown
    write = test_slim.SlimTest.write
    call = test_slim.SlimTest.call
    note = test_slim.SlimTest.note
    slim = test_slim.SlimTest.slim

    def listed(self, *present, absent=()):
        index = (self.root / "INDEX.md").read_text(encoding="utf-8")
        for ident in present:
            self.assertIn(f"[{ident}](", index)
        for ident in absent:
            self.assertNotIn(ident, index)
        self.assertIn("INDEX.md は最新です", self.call("index", "--dry-run"))

    def archive(self, ident, *args):
        return self.slim("demo", "--archive", ident, "--reason", "Obsolete", *args)

    def propose(self, ident, *args):
        out = self.slim("demo", "--propose", ident, "--reason", "Verified", *args, "--apply")
        return next(line.split(": ", 1)[1] for line in out.splitlines() if line.startswith("Proposal ID: "))

    def test_promote_archive_and_restore_update_the_index(self):
        kept = self.note("Kept")
        ident = self.note("Moving", approve=False)
        self.listed(kept, absent=[ident])
        self.call("promote", ident)
        self.listed(kept, ident)
        self.archive(ident, "--apply")
        self.listed(kept, absent=[ident])
        self.call("restore", ident, "--apply")
        self.listed(kept, ident)

    def test_accepted_proposal_updates_the_index_for_both_records(self):
        old = self.note("Old")
        self.slim("demo", "--add", old, "--apply")
        new = self.note("New", approve=False)
        proposal = self.propose(new, "--remove", old)
        self.listed(old, absent=[new])
        self.call("decide", proposal, "--project", "demo", "--accept", "--apply")
        self.listed(new, absent=[old])

    def test_title_with_line_breaks_stays_current_after_promote(self):
        draft = self.write("draft.md", LESSON.format(title="Plain", point="Criterion", evidence="tested")
                           .replace("title: Plain", r'title: "First\r\nSecond"'))
        self.call("remember", "--draft", str(draft), "--agent", "codex")
        [candidate] = (self.root / "inbox").glob("*.md")
        self.call("promote", candidate.stem)
        self.listed(candidate.stem)
        self.assertIn("| First Second |", (self.root / "INDEX.md").read_text(encoding="utf-8"))

    def test_vault_without_an_index_gets_one(self):
        (self.root / "INDEX.md").unlink()
        self.listed(self.note("First"))

    def test_previews_write_nothing(self):
        active, archived = self.note("Active"), self.note("Archived")
        self.archive(archived, "--apply")
        new = self.note("New", approve=False)
        proposal = self.propose(new)
        (self.root / "INDEX.md").unlink()
        before = snapshot(self.root)
        for command in (("promote", new, "--dry-run"), ("restore", archived),
                        ("slim", "--project", "demo", "--archive", active, "--reason", "Obsolete"),
                        ("decide", proposal, "--project", "demo", "--accept")):
            with self.subTest(command[0]):
                self.assertIn("[dry-run] INDEX.md", self.call(*command))
                self.assertEqual(before, snapshot(self.root))

    def each_change(self, check):
        """Run check on every command that changes what is approved."""
        old, archived = self.note("Old"), self.note("Archived")
        self.archive(archived, "--apply")
        self.slim("demo", "--add", old, "--apply")
        new = self.note("New", approve=False)
        proposal = self.propose(new, "--remove", old)
        for command in (("promote", new), ("restore", archived, "--apply"),
                        ("slim", "--project", "demo", "--archive", old, "--reason", "Obsolete", "--apply"),
                        ("decide", proposal, "--project", "demo", "--accept", "--apply")):
            with self.subTest(command[0]), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / "vault"
                shutil.copytree(self.root, root)
                check(root, command, snapshot(root))
                self.assertEqual(run(root, *command)[0], 0)
                self.assertEqual(run(root, "index")[1], "INDEX.md は最新です")

    def failing_at_index(self, error):
        real = transaction._set

        def write(path, data):
            if path.name == "INDEX.md" and not write.failed:
                write.failed = True
                raise error
            real(path, data)
        write.failed = False
        return patch.object(transaction, "_set", write)

    def test_failed_index_write_undoes_the_whole_change(self):
        def check(root, command, before):
            with self.failing_at_index(OSError("disk full")):
                code, out = run(root, *command)
            self.assertEqual((code, "disk full" in out), (1, True), out)
            self.assertEqual(before, snapshot(root))
        self.each_change(check)

    def test_interruption_after_the_index_is_rolled_back_by_recover(self):
        def check(root, command, before):
            real = transaction._patient

            def stop(action, path):
                if path.name == transaction.JOURNAL and path.exists() and (root / "INDEX.md").read_bytes() != index:
                    raise KeyboardInterrupt
                return real(action, path)
            index = (root / "INDEX.md").read_bytes()
            with patch.object(transaction, "_patient", stop), self.assertRaises(KeyboardInterrupt):
                run(root, *command)
            code, out = run(root, "recover", "--rollback")
            self.assertEqual(code, 0, out)
            self.assertIn("Restore: INDEX.md", out)
            self.assertEqual(before, snapshot(root))
        self.each_change(check)


class MissingVaultTest(TestCase):
    reads = (("status", "--project", "demo"), ("status", "--project", "demo", "--learning"),
             ("context", "--project", "demo"), ("search", "x"), ("recall", "x"), ("validate",), ("dedup",),
             ("network", "lesson-20261206-codex-aaaaaa", "--project", "demo"), ("slim", "--project", "demo"))

    def test_reading_reports_a_missing_vault(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "typo"
            for command in self.reads:
                with self.subTest(" ".join(command)):
                    code, out = run(root, *command)
                    self.assertEqual(code, 1, out)
                    for hint in (str(root), "--root", "BRAIN_ROOT", "brain init"):
                        self.assertIn(hint, out)
                    self.assertLessEqual(len(out.splitlines()), 2)
                    self.assertFalse(root.exists())

    def test_empty_vault_and_first_write_work_as_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self.assertEqual(run(root, "recall", "x"), (0, "見つかりませんでした"))
            self.assertEqual(run(root, "validate")[0], 0)
            code, out = run(root / "new", "loop", "begin", "--project", "demo", "--task", "t", "--goal", "Check")
            self.assertEqual(code, 0, out)
