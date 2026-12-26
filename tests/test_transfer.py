from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from brain.cli import main

HANDOFF = "handoff --project demo --agent codex --to claude-code --title UI --done layout --next resize --checks pytest".split()
MISTAKE = "mistake --project demo --agent claude-code --title Bug --symptom blank --cause stale --fix refresh --prevent invalidate --checks reproduced".split()


class TransferTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cli("init")

    def cli(self, *args, expected=0):
        lines = []
        result = main(["--root", str(self.root), *args], out=lines.append)
        self.assertEqual(result, expected, lines)
        return "\n".join(lines)

    def approve(self):
        for path in (self.root / "inbox").glob("*.md"):
            self.cli("promote", path.stem)

    def test_route_and_review(self):
        self.cli(*HANDOFF)
        self.assertIn("candidate", self.cli("status", "--project", "demo"))
        self.assertNotIn("resize", self.cli("context", "--project", "demo"))
        self.approve()
        self.assertIn("Next: resize", self.cli("context", "--project", "demo", "--to", "claude-code"))
        self.assertNotIn("resize", self.cli("context", "--project", "demo", "--to", "codex"))
        self.assertNotIn("resize", self.cli("context", "--project", "other"))

    def test_failure(self):
        self.cli(*MISTAKE)
        self.approve()
        self.cli("validate")
        self.assertEqual(len(list((self.root / "lessons/failure").glob("*.md"))), 1)
        context = self.cli("context", "--project", "demo")
        for value in ["Cause: stale", "Fix: refresh", "Prevention: invalidate"]:
            self.assertIn(value, context)
        self.assertIn("Bug", self.cli("recall", "invalidate"))
        self.assertEqual(len(self.cli("context", "--project", "demo", "--chars", "18")), 18)

    def test_no_writes(self):
        self.cli(*HANDOFF, "--dry-run")
        self.cli(*HANDOFF, "--blocked", "ghp_" + "a"*36, expected=1)
        self.cli(*MISTAKE, "--cause", " ", expected=1)
        self.cli("promote", "../file", expected=1)
        self.assertFalse(list((self.root / "inbox").glob("*.md")))

    def test_latest(self):
        self.cli(*HANDOFF)
        self.cli(*HANDOFF, "--title", "Second", "--next", "deploy")
        self.approve()
        result = self.cli("context", "--project", "demo", "--limit", "1")
        self.assertIn("deploy", result)
        self.assertNotIn("resize", result)

    def candidate(self, *args):
        self.cli(*HANDOFF, "--no-git", *args)
        return next((self.root / "inbox").glob("*.md"))

    def test_selected(self):
        folder = self.root / "skills" / "ui-review"
        note = self.candidate()
        args = ("promote", note.stem, "--skill", "ui-review")
        self.cli(*args, "--dry-run")
        self.assertFalse(folder.exists())
        self.cli(*args)
        guide = folder / "SKILL.md"
        refs = folder / "references.md"
        self.assertIn("references.md", guide.read_text(encoding="utf-8"))
        guide.write_text("custom")
        second = self.candidate("--title", "Another", "--next", "retry")
        self.cli("promote", second.stem, "--skill", "ui-review")
        for item in (note, second):
            self.assertIn(item.stem, refs.read_text(encoding="utf8"))
        self.assertEqual(guide.read_text(encoding="utf-8"), "custom")
        self.assertEqual(self.cli("skills", "sync"), "")
        self.cli("validate")

    def test_selection_guards(self):
        note = self.candidate("--evidence", "hypothesis")
        self.cli("promote", note.stem, "--skill", "ui", expected=1)
        self.approve()
        note = self.candidate("--title", "Review", "--next", "test")
        self.cli("promote", note.stem, "--skill", "../bad", expected=1)
        refs = self.root / "skills/ui/references.md"
        refs.parent.mkdir(parents=True)
        refs.write_text("manual")
        self.cli("promote", note.stem, "--skill", "ui", expected=1)
        self.assertTrue(note.exists())
        self.assertEqual(refs.read_text(encoding="utf-8"), "manual")

    def test_checkout(self):
        import subprocess
        from contextlib import chdir
        with TemporaryDirectory() as tmp, chdir(tmp):
            def git(*args):
                return subprocess.check_output(["git", *args], text=True).strip()
            git("init", "-q", "-b", "demo")
            git("-c", "user.name=Test", "-c", "user.email=test@example.org",
                "commit", "-qm", "base", "--allow-empty")
            sha = git("rev-parse", "HEAD")
            self.root = Path.cwd() / ".brain"
            self.cli("init")
            self.cli(*HANDOFF)
            self.assertIn(sha, next(self.root.glob("inbox/*.md")).read_text(encoding="utf8"))
            self.approve()
            self.assertIn(sha[:12] + " (demo, dirty=false)", self.cli("context", "--project", "demo"))
            git("checkout", "-q", "--detach")
            Path("new").touch()
            self.cli(*HANDOFF, "--next", "retry", "--title", "Retry")
            self.assertIn("detached HEAD, dirty=true", self.cli("status", "--project", "demo"))

    def test_missing_git(self):
        from unittest.mock import patch
        with patch("brain.gitinfo.subprocess.run", side_effect=FileNotFoundError):
            self.cli(*HANDOFF)
        self.assertNotIn("Git:", self.cli("status", "--project", "demo"))
