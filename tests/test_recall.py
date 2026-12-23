"""Regression tests for project-scoped recall and actionable handoffs."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from brain.cli import main
from brain.entry import dump_text, parse_text
from test_brain import LESSON


class RecallTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cli("init")

    def cli(self, *args):
        out = []
        code = main(["--root", str(self.root), *args], out=out.append)
        self.assertEqual(code, 0, out)
        return "\n".join(out)

    def candidate(self, *args):
        before = set(self.root.glob("inbox/*.md"))
        self.cli(*args)
        [path] = set(self.root.glob("inbox/*.md")) - before
        return path

    def note(self, title, project, *, promote=True):
        text = LESSON.format(title=title, point=f"Useful: {title}", evidence="tested")
        # Use a unique temporary path inside the vault's non-entry directory.
        draft = self.root / "templates" / "recall-draft.md"
        draft.write_text(text.replace("project: demo-game", f"project: {project}"), encoding="utf8")
        path = self.candidate("add", "--draft", str(draft), "--agent", "codex")
        if promote:
            self.cli("promote", path.stem)
        return path.stem

    def handoff(self, title, sender="codex", recipient="claude-code", project="demo", *, promote=True):
        path = self.candidate(
            "handoff", "--project", project, "--agent", sender, "--to", recipient,
            "--title", title, "--done", f"Done {title}", "--next", f"Next {title}",
            "--checks", f"Checks {title}", "--no-git")
        if promote:
            self.cli("promote", path.stem)
        return path

    def test_project_recall_and_context_include_only_active_shared_knowledge(self):
        shared = self.note("Shared lesson", "null")
        local = self.note("Local lesson", "demo")
        private = self.note("Other project lesson", "other")
        pending = self.note("Shared unapproved lesson", "null", promote=False)
        # A hand-edited, project-neutral handoff is not shared knowledge.
        global_handoff = self.handoff("Unscoped handoff", promote=False)
        meta, body = parse_text(global_handoff.read_text(encoding="utf8"))
        meta["project"] = None
        global_handoff.write_text(dump_text(meta, body), encoding="utf8")
        self.cli("promote", global_handoff.stem)
        for command in (
            ("recall", "--project", "demo", "--limit", "20"),
            ("context", "--project", "demo", "--to", "claude-code", "--limit", "20"),
        ):
            out = self.cli(*command)
            self.assertIn(shared, out)
            self.assertIn(local, out)
            for eid in (private, pending, global_handoff.stem):
                self.assertNotIn(eid, out)
        # Explicit candidate review by project keeps its original scope.
        self.assertNotIn(pending, self.cli("recall", "--project", "demo", "--status", "candidate"))
        self.assertIn(pending, self.cli("recall", "--status", "candidate"))

    def test_context_latest_active_handoff_per_route_and_status_history(self):
        old = self.handoff("Old handoff", promote=False)
        newest = self.handoff("New handoff")
        # Late approval must not make a stale instruction actionable again.
        with patch.dict("os.environ", {"BRAIN_TODAY": "2099-01-01"}):
            self.cli("promote", old.stem)
        pending = self.handoff("Pending handoff", promote=False)
        other_sender = self.handoff("Another sender", sender="dots")
        other_recipient = self.handoff("Another recipient", recipient="muse")
        other_project = self.handoff("Other project", project="other")
        context = self.cli("context", "--project", "demo", "--to", "claude-code", "--limit", "20")
        for eid in (newest.stem, other_sender.stem):
            self.assertIn(eid, context)
        for eid in (old.stem, pending.stem, other_recipient.stem, other_project.stem):
            self.assertNotIn(eid, context)
        all_routes = self.cli("context", "--project", "demo", "--limit", "20")
        self.assertIn(other_recipient.stem, all_routes)
        self.assertNotIn(old.stem, all_routes)
        history = self.cli("status", "--project", "demo", "--to", "claude-code", "--limit", "20")
        self.assertIn(old.stem, history)
        self.assertIn(newest.stem, history)
        self.assertIn(pending.stem, history)
        self.assertNotIn(other_recipient.stem, history)
        self.assertNotIn(other_project.stem, history)

    def test_context_prioritizes_handoff_and_project_lessons_before_newer_shared(self):
        with patch.dict("os.environ", {"BRAIN_TODAY": "2026-01-01"}):
            handoff = self.handoff("Actionable handoff")
        with patch.dict("os.environ", {"BRAIN_TODAY": "2026-01-02"}):
            shared = [self.note(f"Shared lesson {i}", "null") for i in range(5)]

        command = ("context", "--project", "demo", "--to", "claude-code")
        out = self.cli(*command)
        self.assertIn(handoff.stem, out.splitlines()[0])
        self.assertEqual(sum(eid in out for eid in shared), 4)

        # Local lessons also outrank newer shared lessons, and each group
        # retains the existing newest-first ordering before the item limit.
        with patch.dict("os.environ", {"BRAIN_TODAY": "2026-01-01"}):
            older = self.note("Older local lesson", "demo")
        with patch.dict("os.environ", {"BRAIN_TODAY": "2026-01-02"}):
            newer = self.note("Newer local lesson", "demo")
            newer_handoff = self.handoff("Newer route handoff", sender="dots")
        with patch.dict("os.environ", {"BRAIN_TODAY": "2026-01-03"}):
            newer_shared = self.note("Newest shared lesson", "null")
        out = self.cli(*command)
        rows = [line for line in out.splitlines() if line.startswith("[active /")]
        expected = [newer_handoff.stem, handoff.stem, newer, older, newer_shared]
        self.assertEqual(len(rows), len(expected))
        for row, eid in zip(rows, expected):
            self.assertIn(eid, row)

    def test_recall_unicode_width_combining_and_case_normalization(self):
        eid = self.note("ＲＥＶＩＥＷ ﾚﾋﾞｭｰ cafe\u0301", "demo")
        out = self.cli("recall", "review", "レビュー", "CAFÉ", "--project", "demo")
        self.assertIn(eid, out)
        # Still a lexical all-terms search, not synonym expansion.
        self.assertNotIn(eid, self.cli("recall", "review", "absent", "--project", "demo"))
