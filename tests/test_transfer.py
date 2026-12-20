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
