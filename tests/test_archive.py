"""Archive is a reversible move, not a destructive edit."""
from unittest import TestCase
from unittest.mock import patch
import test_slim
from test_brain import snapshot
from brain import transaction

class ArchiveTest(TestCase):
    setUp = test_slim.SlimTest.setUp
    tearDown = test_slim.SlimTest.tearDown
    write = test_slim.SlimTest.write
    call = test_slim.SlimTest.call
    note = test_slim.SlimTest.note
    focus = test_slim.SlimTest.focus
    slim = test_slim.SlimTest.slim
    apply = test_slim.SlimTest.apply

    def archive(self, ident, project="demo", apply=True, success=True):
        return self.slim(project, "--archive", ident, "--reason", "Obsolete criterion",
                         *(["--apply"] if apply else []), success=success)

    def test_roundtrip_excludes_all_views_and_preserves_raw_bytes(self):
        ident = self.note("Original criterion")
        path = self.root/"lessons"/"success"/(ident+".md")
        raw = b"\xef\xbb\xbf"+path.read_bytes().replace(b"\n",b"\r\n")
        path.write_bytes(raw)
        self.apply("demo", "--add", ident)
        before = snapshot(self.root)
        self.archive(ident, apply=False)
        self.assertEqual(before, snapshot(self.root))
        self.archive(ident)
        self.assertFalse(path.exists())
        self.assertNotIn(ident, self.slim())
        for cmd in (("recall","--project","demo"),("context","--project","demo"),("status","--project","demo")):
            self.assertNotIn(ident,self.call(*cmd))
        self.call("validate")
        archived = snapshot(self.root)
        self.call("restore",ident)
        self.assertEqual(archived,snapshot(self.root))
        self.call("restore",ident,"--apply")
        self.assertEqual(raw,path.read_bytes())
        self.assertIn(ident,self.call("recall","--project","demo"))
        self.assertNotIn(ident,self.slim())
        self.call("validate")

    def test_common_archive_is_explicit_and_removes_all_pins(self):
        ident=self.note("Shared criterion","null")
        self.apply("demo","--add",ident)
        self.apply("common","--add",ident)
        before=snapshot(self.root)
        self.archive(ident,success=False)
        self.assertEqual(before,snapshot(self.root))
        self.assertIn("demo",self.archive(ident,"common",apply=False))
        self.archive(ident,"common")
        self.assertNotIn(ident,self.slim())
        self.assertNotIn(ident,self.slim("common"))
        self.call("validate")

    def test_restore_refuses_modified_archive_or_collision(self):
        ident=self.note("Original criterion")
        self.archive(ident)
        path=self.root/"archive"/"records"/(ident+".original")
        raw=path.read_bytes()
        path.write_bytes(raw+b"modified")
        before=snapshot(self.root)
        self.call("restore",ident,"--apply",success=False)
        self.call("validate",success=False)
        self.assertEqual(before,snapshot(self.root))
        path.write_bytes(raw)
        target=self.root/"lessons"/"success"/(ident+".md")
        target.write_bytes(raw)
        before=snapshot(self.root)
        self.call("restore",ident,"--apply",success=False)
        self.assertEqual(before,snapshot(self.root))

    def test_both_transactions_recover(self):
        ident=self.note("Original criterion")
        self.apply("demo","--add",ident)
        for command in (lambda:self.archive(ident),lambda:self.call("restore",ident,"--apply")):
            before=snapshot(self.root)
            real=transaction._set
            def interrupt(path,data):
                real(path,data)
                raise KeyboardInterrupt()
            with patch.object(transaction,"_set",side_effect=interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    command()
            self.call("recover","--rollback")
            self.assertEqual(before,snapshot(self.root))
            command()
        self.call("validate")

    def test_skill_reference_is_removed_and_restored(self):
        ident=self.note("Skill note",approve=False)
        self.call("promote",ident,"--skill","review")
        refs=self.root/"skills"/"review"/"references.md"
        guide=refs.with_name("SKILL.md")
        guide_bytes=guide.read_bytes()
        self.assertIn(ident,refs.read_text(encoding="utf-8"))
        self.archive(ident)
        self.assertNotIn(ident,refs.read_text(encoding="utf-8"))
        self.call("restore",ident,"--apply")
        self.assertIn(ident,refs.read_text(encoding="utf-8"))
        self.assertEqual(guide_bytes,guide.read_bytes())
        self.call("validate")

    def test_archived_original_is_not_markdown_to_older_versions(self):
        ident = self.note("Legacy compatibility")
        source = self.root/"lessons"/"success"/(ident+".md")
        raw = b"\xef\xbb\xbf" + source.read_bytes().replace(b"\n", b"\r\n")
        source.write_bytes(raw)
        before = set((self.root/"archive").rglob("*.md"))
        self.archive(ident)
        self.assertEqual(before, set((self.root/"archive").rglob("*.md")))
        self.call("restore", ident, "--apply")
        self.assertEqual(raw, source.read_bytes())
