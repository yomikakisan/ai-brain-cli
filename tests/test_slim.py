"""Acceptance tests for the v0.5 focus list (disposable vaults only)."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import contextlib
import io
import json

import test_brain as fixture
from test_brain import LESSON, run, snapshot


class SlimTest(TestCase):
    setUp = fixture.BrainTest.setUp
    tearDown = fixture.BrainTest.tearDown
    write = fixture.BrainTest.write

    def call(self, *args, success=True):
        # A missing parser in the pre-fix version is still a failed CLI call.
        with contextlib.redirect_stderr(io.StringIO()):
            try:
                code, out = run(self.root, *args)
            except SystemExit as exc:
                code, out = exc.code, "CLI parser rejected command"
        self.assertEqual(code == 0, success, out)
        return out

    def note(self, label, project="demo", evidence="tested", approve=True):
        f = self.write(f"draft-{label}.md", LESSON.format(
            title=label, point=f"Decision criterion for {label}", evidence=evidence
        ).replace("project: demo-game", f"project: {project}"))
        before = set((self.root / "inbox").glob("*.md"))
        self.call("remember", "--draft", str(f), "--agent", "codex")
        [candidate] = set((self.root / "inbox").glob("*.md")) - before
        if approve:
            self.call("promote", candidate.stem)
        return candidate.stem

    def focus(self, project):
        return self.root / "state" / "projects" / project / "focus.json"

    def slim(self, project="demo", *args, success=True):
        return self.call("slim", "--project", project, *args, success=success)

    def apply(self, project, *args, success=True):
        return self.slim(project, *args, "--apply", success=success)

    def test_mistake_focus_shows_symptom_and_prevention_on_one_line(self):
        self.call("mistake", "--project", "demo", "--agent", "claude-code",
                  "--title", "表示不良", "--symptom", "画面が白い", "--cause", "古いキャッシュ",
                  "--fix", "再読込", "--prevent", "ファイル名に版番号を付ける", "--checks", "手元で再現")
        [entry] = list((self.root/"inbox").glob("*.md"))
        ident = entry.stem
        self.call("promote", ident)
        original = (self.root/"lessons"/"failure"/(ident+".md")).read_bytes()
        self.apply("demo", "--add", ident)
        row = next(x for x in self.slim().splitlines() if x.endswith("| "+ident))
        self.assertEqual("- 表示不良: 画面が白い → ファイル名に版番号を付ける | 観測 | 使用 0 | 有用 0 | "+ident, row)
        self.assertEqual(original,(self.root/"lessons"/"failure"/(ident+".md")).read_bytes())

    def test_corrupt_unrelated_focus_does_not_block_scoped_view(self):
        ident = self.note("Gamma decision", "gamma")
        self.apply("gamma", "--add", ident)
        path = self.focus("alpha")
        path.parent.mkdir(parents=True)
        path.write_text("{", encoding="utf8")
        before = snapshot(self.root)
        self.assertIn(ident, self.slim("gamma"))
        self.assertIn(ident, self.call("status", "--project", "gamma", "--learning"))
        self.assertIn("state/projects/alpha/focus.json", self.slim("alpha", success=False))
        self.assertIn("state/projects/alpha/focus.json", self.call("validate", success=False))
        self.assertEqual(before, snapshot(self.root))

    def test_empty_vault_and_existing_status_are_read_only(self):
        before = snapshot(self.root)
        self.assertIn("demo: 0/7", self.slim())
        self.assertIn("demo: 0/7", self.call("status", "--project", "demo", "--learning"))
        self.assertEqual("No matching records.", self.call("status", "--project", "demo"))
        self.assertEqual(before, snapshot(self.root))

    def test_preview_explicit_apply_and_same_view(self):
        eid = self.note("Read the requirements")
        before = snapshot(self.root)
        out = self.slim("demo", "--add", eid)
        self.assertIn(eid, out)
        self.assertIn("Preview", out)
        self.assertEqual(before, snapshot(self.root))
        self.slim("demo", "--add", eid, "--dry-run")
        self.assertEqual(before, snapshot(self.root))
        self.apply("demo", "--add", eid)
        after = snapshot(self.root)
        self.assertEqual(set(after) - set(before), {"state/projects/demo/focus.json"})
        self.assertEqual(before, {k: after[k] for k in before})
        view = self.slim()
        self.assertIn("demo: 1/7", view)
        self.assertIn("Decision criterion", view)
        self.assertTrue(self.call("status", "--project", "demo", "--learning").startswith(view))
        self.assertIn(eid, self.call("recall", "--project", "demo"))
        self.call("validate")

    def test_combined_cap_and_atomic_swap_preserve_original(self):
        common = self.note("Shared criterion", "null")
        self.apply("common", "--add", common)
        ids = [self.note(f"Criterion {i}") for i in range(7)]
        for eid in ids[:6]:
            self.apply("demo", "--add", eid)
        before = snapshot(self.root)
        self.assertIn("7/7", self.slim())
        self.assertIn("new-project: 1/7", self.slim("new-project"))
        self.apply("demo", "--add", ids[6], success=False)
        self.assertEqual(before, snapshot(self.root))
        self.apply("demo", "--add", ids[6], "--remove", ids[0])
        view = self.slim()
        self.assertIn("7/7", view)
        self.assertNotIn(ids[0], view)
        self.assertIn(ids[6], view)
        self.assertIn(ids[0], self.call("recall", "--project", "demo", "--limit", "20"))
        self.assertTrue((self.root / "lessons" / "success" / (ids[0] + ".md")).is_file())
        self.call("validate")

    def test_common_update_checks_all_projects_and_deduplicates(self):
        shared = self.note("Shared A", "null")
        self.apply("demo", "--add", shared)
        local = [self.note(f"Local {i}") for i in range(6)]
        for eid in local:
            self.apply("demo", "--add", eid)
        self.apply("common", "--add", shared)  # already local: no extra slot
        view = self.slim()
        self.assertIn("7/7", view)
        self.assertEqual(sum(line.endswith("| " + shared) for line in view.splitlines()), 1)
        extra = self.note("Shared B", "null")
        before = snapshot(self.root)
        self.apply("common", "--add", extra, success=False)
        self.assertEqual(before, snapshot(self.root))
        self.apply("demo", "--remove", local[0])
        self.apply("common", "--add", extra)
        self.assertIn("7/7", self.slim())
        self.assertIn("common: 2/7", self.slim("common"))

    def test_eligibility_excludes_handoffs_hypotheses_candidates_and_other_project(self):
        pending = self.note("Unapproved", approve=False)
        hypothesis = self.note("Hypothesis", evidence="hypothesis")
        other = self.note("Other project", "other")
        local = self.note("Local note")
        self.call("handoff", "--project", "demo", "--agent", "codex", "--to",
                  "dots", "--title", "Work in progress", "--done", "Work",
                  "--checks", "Checked", "--next", "Continue", "--no-git")
        [handoff] = [p.stem for p in (self.root/"inbox").glob("workflow-*.md")]
        self.call("promote", handoff)
        before = snapshot(self.root)
        for eid in (pending, hypothesis, other, handoff):
            self.apply("demo", "--add", eid, success=False)
        self.apply("common", "--add", local, success=False)
        self.assertEqual(before, snapshot(self.root))
        self.assertIn(handoff, self.call("status", "--project", "demo"))
        view = self.call("status", "--project", "demo", "--learning")
        self.assertIn("demo: 0/7", view)
        self.assertIn(handoff, view)

    def test_missing_and_edited_refs_warn_and_keep_other_operations_available(self):
        one, two = [self.note(n) for n in ("One", "Two")]
        for eid in (one, two):
            self.apply("demo", "--add", eid)
        p = self.root/"lessons"/"success"/(one+".md")
        p.write_text(p.read_text(encoding="utf-8").replace("Decision criterion", "Changed without approval"), encoding="utf-8")
        q = self.root/"lessons"/"success"/(two+".md")
        q.unlink()
        out = self.slim()
        self.assertIn("要再承認", out)
        self.assertNotIn("Changed without approval", out)
        self.assertIn("使えません", out)
        self.assertIn("要再承認", self.call("validate"))
        self.apply("demo", "--remove", two)
        self.apply("demo", "--remove", one)
        self.assertIn("demo: 0/7", self.slim())
        self.assertIn(one, self.call("recall", "--project", "demo"))

    def test_existing_notes_and_handoffs_are_not_capped(self):
        ids = [self.note(f"Normal {i}") for i in range(9)]
        self.assertIn("demo: 0/7", self.slim())
        out = self.call("recall", "--project", "demo", "--limit", "20")
        self.assertTrue(all(eid in out for eid in ids))

    def test_transaction_recovery_preserves_focus(self):
        eid = self.note("First")
        self.apply("demo", "--add", eid)
        new = self.note("Second")
        before = snapshot(self.root)
        unlink = Path.unlink
        def interrupt(path, *args, **kwargs):
            if path.name == ".brain-transaction.json":
                raise KeyboardInterrupt
            return unlink(path, *args, **kwargs)
        with patch.object(Path, "unlink", interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.apply("demo", "--add", new)
        self.assertTrue((self.root/".brain-transaction.json").exists())
        self.call("validate", success=False)
        self.call("recover", "--rollback")
        self.assertEqual(before, snapshot(self.root))

    def test_validate_rejects_overflow_and_remove_recovers(self):
        ids = [self.note(f"Local criterion {i}") for i in range(7)]
        for ident in ids:
            self.apply("demo", "--add", ident)
        extra = self.note("Shared extra", "null")
        self.apply("other", "--add", extra)
        path = self.focus("demo")
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["focus"].append(json.loads(self.focus("other").read_text(encoding="utf-8"))["focus"][0])
        path.write_text(json.dumps(payload), encoding="utf-8")
        self.assertIn("8/7", self.call("validate", success=False))
        view = self.slim()
        self.assertIn("demo: 8/7", view)
        self.assertEqual(sum(" | " in line for line in view.splitlines()), 7)
        self.apply("demo", "--remove", extra)
        self.call("validate")

    def test_reapproval_of_edited_ref_is_explicit(self):
        ident = self.note("Original")
        self.apply("demo", "--add", ident)
        path = self.root/"lessons"/"success"/(ident+".md")
        path.write_text(path.read_text(encoding="utf-8").replace("Decision criterion", "Updated criterion"), encoding="utf-8")
        before = snapshot(self.root)
        self.slim("demo", "--add", ident, "--remove", ident)
        self.assertEqual(before, snapshot(self.root))
        self.assertIn("要再承認", self.slim())
        self.apply("demo", "--add", ident, "--remove", ident)
        self.assertIn("Updated criterion", self.slim())
        self.assertNotIn("要再承認", self.call("validate"))

    def test_malformed_state_fails_validation_and_symlinks_are_rejected(self):
        eid = self.note("First")
        self.apply("demo", "--add", eid)
        path = self.focus("demo")
        path.write_text(json.dumps({"schema_version": 1, "focus": ["bad"]}))
        self.call("validate", success=False)
        self.slim("demo", success=False)
        self.slim("../outside", success=False)
        path.unlink()
        outside = self.tmp/"outside.json"
        outside.write_text("unchanged")
        try:
            path.symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symlink unavailable")
        self.slim("demo", success=False)
        self.assertEqual("unchanged", outside.read_text(encoding="utf-8"))

    def test_common_is_never_a_lesson_project(self):
        # Shared lessons have `project: null`; a literal "common" project is unreachable.
        code, out = run(self.root, "mistake", "--project", "common", "--agent", "codex",
                        "--title", "t", "--symptom", "s", "--cause", "c", "--fix", "f",
                        "--prevent", "p", "--checks", "k")
        self.assertEqual(code, 1, out)
        self.assertIn("project: null", out)
        self.assertEqual([], list((self.root / "inbox").glob("*.md")))

    def test_record_already_saved_as_common_project_is_not_proposed_as_shared(self):
        # Older versions could save this; accepting it pinned an unusable row.
        run(self.root, "mistake", "--project", "demo", "--agent", "codex", "--title", "t",
            "--symptom", "s", "--cause", "c", "--fix", "f", "--prevent", "p", "--checks", "k")
        path = next((self.root / "inbox").glob("*.md"))
        path.write_bytes(path.read_bytes().replace(b"project: demo", b"project: common"))
        code, out = run(self.root, "slim", "--project", "common", "--propose", path.stem,
                        "--reason", "r", "--apply")
        self.assertEqual(code, 1, out)
        self.assertEqual(0, run(self.root, "validate")[0])

    def test_only_a_handoff_with_a_recipient_may_use_the_common_project(self):
        draft = self.tmp / "handoff-tag.md"
        for tags, accepted in (("[handoff]", False), ("1", False), ("[handoff, to-codex]", True)):
            with self.subTest(tags):
                draft.write_text(fixture.LESSON.format(title=tags.strip("[]"), point=tags, evidence="tested")
                                 .replace("demo-game", "common").replace("[mvp]", tags), encoding="utf-8")
                code, out = run(self.root, "remember", "--draft", str(draft), "--agent", "codex")
                self.assertEqual(code, 0 if accepted else 1, out)
                self.assertEqual(int(accepted), len(list((self.root / "inbox").glob("*.md"))))
