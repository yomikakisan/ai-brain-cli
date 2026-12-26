"""Task recording and real-use counts, with disposable test vaults."""
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import contextlib
import io
import json
import shutil
import subprocess

import test_brain as fixture
from test_brain import LESSON, run, snapshot


class LoopTest(TestCase):
    setUp = fixture.BrainTest.setUp
    tearDown = fixture.BrainTest.tearDown
    write = fixture.BrainTest.write

    def call(self, *args, success=True):
        with contextlib.redirect_stderr(io.StringIO()):
            try:
                code, out = run(self.root, *args)
            except SystemExit as exc:
                code, out = exc.code, "CLI parser rejected command"
        self.assertEqual(code == 0, success, out)
        return out

    def note(self, name, project="demo", approve=True, evidence="tested"):
        draft = self.write(f"draft-{name}.md", LESSON.format(
            title=name, point=f"Decision criterion {name}", evidence=evidence
        ).replace("project: demo-game", f"project: {project}"))
        before = set((self.root/"inbox").glob("*.md"))
        self.call("remember", "--draft", str(draft), "--agent", "codex")
        [p] = set((self.root/"inbox").glob("*.md")) - before
        if approve:
            self.call("promote", p.stem)
        return p.stem

    def begin(self, task="work", project="demo", goal="Check actual behavior", recipient="codex", *extra, success=True):
        args = ["loop", "begin", "--project", project, "--task", task, "--goal", goal]
        if recipient is not None:
            args.extend(["--to", recipient])
        return self.call(*args, *extra, success=success)

    def finish(self, task="work", project="demo", *extra, checks="Tests passed", success=True):
        return self.call("loop", "finish", "--project", project, "--task", task,
                         "--checks", checks, *extra, success=success)

    def task(self, project, task):
        return self.root/"state"/"projects"/project/"tasks"/(task+".json")

    def pin(self, project, ident):
        self.call("slim", "--project", project, "--add", ident, "--apply")

    def stats(self, project, eid):
        out = self.call("status", "--project", project, "--learning")
        return next(line for line in out.splitlines() if line.endswith("| " + eid))

    def handoff(self, title="Menu", recipient="codex"):
        before = set((self.root/"inbox").glob("*.md"))
        self.call("handoff", "--project", "demo", "--agent", "dots", "--to", recipient,
                  "--title", title, "--done", "Menu partly implemented", "--checks", "Test",
                  "--next", "Continue menu change", "--no-git")
        [path] = set((self.root/"inbox").glob("*.md")) - before
        self.call("promote", path.stem)
        return path.stem

    def test_multiple_senders_same_recipient_remain_visible_after_finish(self):
        old = self.handoff("古いメニュー修正")
        handoffs = []
        for sender, title, done in (("dots","メニュー修正","途中"), ("claude-code","ログイン修正","途中です")):
            before = set((self.root/"inbox").glob("*.md"))
            self.call("handoff","--project","demo","--agent",sender,"--to","codex",
                      "--title",title,"--done",done,"--checks","確認","--next","続き","--no-git")
            [path] = set((self.root/"inbox").glob("*.md"))-before
            self.call("promote",path.stem)
            handoffs.append((path.stem,title))
        out = self.begin("login",goal="ログイン")
        self.assertIn("Handoff: "+old,out)
        for ident,title in handoffs:
            self.assertIn("Handoff: "+ident,out)
            self.assertIn(title,out)
        login = handoffs[1][0]
        self.finish("login", "demo", "--used", login)
        out = self.begin("menu",goal="メニュー")
        self.assertIn("Handoff: "+old,out)
        self.assertIn("Handoff: "+handoffs[0][0],out)
        self.assertIn("受け取り済みの引き継ぎ："+handoffs[1][1],out)
        self.assertNotIn("Handoff: "+login,out)
        out = self.begin("login",goal="ログイン")
        self.assertIn("Handoff: "+login,out)
        self.assertNotIn("Handoff: "+old,out)

    def test_cross_branch_duplicate_candidate_does_not_block_gamma(self):
        if not shutil.which("git"):
            self.skipTest("Git required for isolated branch merge")
        candidate = self.note("Common candidate","null",approve=False)
        def git(*args):
            result = subprocess.run(["git","-C",str(self.root),"-c","user.name=Test",
                                     "-c","user.email=test@example.com",*args],
                                    capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
        git("init","-b","main")
        git("add",".")
        git("commit","-m","Candidate")
        for branch,project in (("x","alpha"),("y","beta")):
            git("checkout","-b",branch,"main")
            self.begin("work",project)
            self.finish("work",project,"--candidate",candidate)
            git("add","state")
            git("commit","-m",project)
            git("checkout","main")
        git("merge","--no-edit","x")
        git("merge","--no-edit","y")
        self.assertIn("Task started",self.begin("work","gamma"))
        self.assertIn("Task finished",self.finish("work","gamma"))
        error = self.call("validate",success=False)
        self.assertIn("Candidate already linked",error)
        self.assertIn(candidate,error)

    def test_corrupt_unrelated_task_and_focus_do_not_get_read_on_begin_finish(self):
        self.begin("work","alpha")
        task = self.task("alpha","work")
        task.write_text("{",encoding="utf8")
        focus = self.root/"state"/"projects"/"alpha"/"focus.json"
        focus.write_text("{",encoding="utf8")
        proposal = self.root/"state/projects/alpha/proposals"/("a" * 32 + ".json")
        proposal.parent.mkdir(parents=True)
        proposal.write_text("{", encoding="utf8")
        original = Path.read_text
        def guard(path,*args,**kwargs):
            if path in (task,focus,proposal):
                raise AssertionError("Unrelated project file was read")
            return original(path,*args,**kwargs)
        with patch.object(Path,"read_text",guard):
            self.assertIn("Task started",self.begin("work","gamma"))
            self.assertIn("Task finished",self.finish("work","gamma"))
        self.assertIn("alpha",self.call("validate",success=False))

    def test_empty_loop_no_candidate_and_readonly_resume(self):
        before = snapshot(self.root)
        self.assertIn("0/7", self.begin())
        after = snapshot(self.root)
        self.assertEqual(set(after) - set(before), {"state/projects/demo/tasks/work.json"})
        self.begin(recipient="dots")
        self.assertEqual(json.loads(self.task("demo","work").read_text(encoding="utf-8"))["to"], "dots")
        self.begin(goal="Different goal", success=False)
        self.finish()
        done = snapshot(self.root)
        self.assertIn("Task already finished", self.begin())
        self.finish()
        self.assertEqual(done, snapshot(self.root))
        self.finish(checks="Different", success=False)
        self.assertEqual(done, snapshot(self.root))
        self.assertIn("No candidate", self.finish())
        self.call("validate")

    def test_finish_without_candidate_needs_no_further_selection(self):
        self.begin()
        before = snapshot(self.root)
        out = self.finish()
        self.assertIn("No candidate", out)
        self.assertIn("Next: none", out)
        self.assertNotIn("Review selection:", out)
        self.assertEqual(set(snapshot(self.root)), set(before))
        done = snapshot(self.root)
        self.assertEqual(out, self.finish())
        self.assertEqual(done, snapshot(self.root))

    def test_finish_guides_new_candidate_without_creating_proposal(self):
        candidate = self.note("New verified lesson", approve=False)
        self.begin()
        before = snapshot(self.root)
        out = self.finish("work", "demo", "--candidate", candidate)
        self.assertIn("Next: review candidate", out)
        self.assertIn("brain slim --project demo", out)
        self.assertIn("--propose " + candidate, out)
        self.assertEqual(set(snapshot(self.root)), set(before))
        self.assertEqual(before["inbox/" + candidate + ".md"],
                         snapshot(self.root)["inbox/" + candidate + ".md"])
        self.assertFalse((self.root/"state/projects/demo/proposals").exists())

    def test_finish_pending_proposal_requires_human_review_not_another_proposal(self):
        pending = self.note("Pending lesson", approve=False)
        other = self.note("New lesson", approve=False)
        recorded = self.call("slim", "--project", "demo", "--propose", pending,
                             "--reason", "Verified", "--apply")
        ident = next(l.split(": ", 1)[1] for l in recorded.splitlines()
                     if l.startswith("Proposal ID: "))
        self.begin("one")
        self.begin("two")
        for task, args in (("one", []), ("two", ["--candidate", other])):
            before = snapshot(self.root)
            out = self.finish(task, "demo", *args)
            self.assertIn("Next: human review pending proposal", out)
            self.assertIn(ident, out)
            self.assertNotIn("--propose", out)
            after = snapshot(self.root)
            self.assertEqual(set(after), set(before))
            self.assertEqual(before[f"state/projects/demo/proposals/{ident}.json"],
                             after[f"state/projects/demo/proposals/{ident}.json"])

    def test_finish_common_candidate_uses_common_proposal_scope(self):
        shared = self.note("Common lesson", "null", approve=False)
        self.begin("one")
        out = self.finish("one", "demo", "--candidate", shared)
        self.assertIn("brain slim --project common", out)
        self.assertNotIn("brain slim --project demo", out)
        self.call("slim", "--project", "common", "--propose", shared,
                  "--reason", "Verified", "--apply")
        self.begin("two")
        other = self.note("Second shared", "null", approve=False)
        out = self.finish("two", "demo", "--candidate", other)
        self.assertIn("Next: human review pending proposal", out)
        self.assertIn("common", out)
        self.assertNotIn("--propose", out)

    def test_finish_hypothesis_or_approved_candidate_not_proposed(self):
        assumption = self.note("Uncertain", approve=False, evidence="hypothesis")
        self.begin("one")
        out = self.finish("one", "demo", "--candidate", assumption)
        self.assertIn("Next: verify hypothesis", out)
        self.assertNotIn("--propose", out)
        approved = self.note("Reviewed during task")
        self.begin("two")
        out = self.finish("two", "demo", "--candidate", approved)
        self.assertIn("Next: candidate already approved", out)
        self.assertNotIn("--propose", out)
        self.call("slim", "--project", "demo", "--archive", approved,
                  "--reason", "Now obsolete", "--apply")
        before = snapshot(self.root)
        out = self.finish("two", "demo", "--candidate", approved)
        self.assertIn("Next: candidate unavailable", out)
        self.assertNotIn("--propose", out)
        self.assertEqual(before, snapshot(self.root))

    def test_finish_proposal_error_reports_but_keeps_task_finished(self):
        candidate = self.note("New", approve=False)
        self.begin()
        path = self.root/"state/projects/demo/proposals"/("a" * 32 + ".json")
        path.parent.mkdir(parents=True)
        path.write_text("{", encoding="utf8")
        before = snapshot(self.root)
        out = self.finish("work", "demo", "--candidate", candidate)
        self.assertIn("Next: proposal status unavailable", out)
        self.assertIn("brain validate", out)
        self.assertNotIn("--propose", out)
        self.assertEqual(json.loads(self.task("demo", "work").read_text(encoding="utf-8"))["status"], "finished")
        self.assertEqual(before[path.relative_to(self.root).as_posix()],
                         snapshot(self.root)[path.relative_to(self.root).as_posix()])

    def test_usage_and_outcomes_are_real_and_idempotent(self):
        ids = [self.note(name) for name in ("Helpful", "Not useful", "Unknown")]
        for ident in ids:
            self.pin("demo", ident)
        self.begin()
        self.assertIn("使用 0 | 有用 0", self.stats("demo", ids[0]))
        self.finish("work", "demo", "--helped", ids[0], success=False)
        self.finish("work", "demo", "--used", ids[0], "--helped", ids[0], success=False)
        args = ["--used",ids[0],"--used",ids[1],"--used",ids[2],"--used",ids[0],
                "--helped",ids[0],"--not-helped",ids[1],"--evidence","Avoided the known regression"]
        self.finish("work","demo",*args)
        self.assertIn("使用 1 | 有用 1 | " + ids[0], self.stats("demo",ids[0]))
        self.assertIn("使用 1 | 有用 0 | 非有用 1 | " + ids[1], self.stats("demo",ids[1]))
        self.assertIn("使用 1 | 有用 0 | 未評価 1 | " + ids[2], self.stats("demo",ids[2]))
        before = snapshot(self.root)
        self.finish("work","demo",*args)
        self.assertEqual(before, snapshot(self.root))
        self.assertIn("使用 1 | 有用 1", self.stats("demo",ids[0]))

    def test_common_usage_aggregates_but_local_is_scoped(self):
        shared,local = self.note("Shared","null"),self.note("Local")
        self.pin("common",shared)
        self.pin("demo",local)
        for proj in ("demo","other"):
            self.begin(project=proj)
            args=["--used",shared,"--helped",shared,"--evidence","Checked actual result"]
            if proj == "demo":
                args += ["--used",local]
            self.finish("work",proj,*args)
        self.assertIn("使用 2 | 有用 2",self.stats("new",shared))
        self.assertIn("使用 2 | 有用 2",self.stats("demo",shared))
        self.assertIn("使用 1 | 有用 0",self.stats("demo",local))
        self.assertNotIn(local,self.call("status","--project","other","--learning"))

    def test_candidate_is_optional_not_promoted_or_pinned(self):
        candidate=self.note("New candidate",approve=False)
        other=self.note("Other candidate","other",False)
        self.begin("one")
        self.finish("one","demo","--candidate",other,success=False)
        self.finish("one","demo","--candidate",candidate,"--candidate",other,success=False)
        before=snapshot(self.root)
        out=self.finish("one","demo","--candidate",candidate)
        self.assertIn(candidate,out)
        self.assertTrue((self.root/"inbox"/(candidate+".md")).is_file())
        self.assertIn("0/7",self.call("slim","--project","demo"))
        self.assertEqual(set(snapshot(self.root))-set(before),set())
        self.begin("two")
        self.finish("two","demo","--candidate",candidate)
        self.assertIn("Candidate already linked",self.call("validate",success=False))

    def test_handoff_title_survives_other_completion_and_own_resume(self):
        ident=self.handoff()
        self.assertIn("Continue menu change",self.begin("typo"))
        self.finish("typo","demo","--used",ident)
        out=self.begin("menu")
        self.assertIn("受け取り済みの引き継ぎ：Menu",out)
        self.assertNotIn("Continue menu change",out)
        self.assertIn(ident,self.begin("typo"))
        self.assertIn("Continue menu change",self.begin("typo"))

    def test_parallel_receivers_and_unassigned_do_not_lose_handoff(self):
        ident=self.handoff("Menu","claude-code")
        self.assertIn(ident,self.begin("no-to",recipient=None))
        self.finish("no-to")
        self.assertIn(ident,self.begin("one",recipient="claude-code"))
        self.assertIn(ident,self.begin("two",recipient="claude-code"))
        self.finish("one","demo","--used",ident)
        self.assertIn("Continue menu change",self.begin("two",recipient="claude-code"))
        self.assertIn("受け取り済みの引き継ぎ：Menu",self.begin("three",recipient="claude-code"))
        self.assertNotIn(ident,self.begin("different",recipient="dots"))

    def test_parallel_tasks_separate_files_and_no_focus_edits(self):
        eid=self.note("Criterion")
        self.pin("demo",eid)
        focus=self.root/"state"/"projects"/"demo"/"focus.json"
        original=focus.read_bytes()
        self.begin("one")
        one=self.task("demo","one").read_bytes()
        self.begin("two")
        self.finish("two")
        self.assertEqual(one,self.task("demo","one").read_bytes())
        self.assertEqual(original,focus.read_bytes())

    def test_task_recovery_and_input_guards(self):
        other=self.note("Other","other")
        self.begin()
        self.finish("work","demo","--used",other,success=False)
        self.begin(goal="sk-"+"x"*24, success=False)
        self.finish("work","demo","--evidence","sk-"+"x"*24,success=False)
        before=snapshot(self.root)
        unlink=Path.unlink
        def break_after_write(path,*a,**kw):
            if path.name==".brain-transaction.json":
                raise KeyboardInterrupt
            return unlink(path,*a,**kw)
        with patch.object(Path,"unlink",break_after_write):
            with self.assertRaises(KeyboardInterrupt):
                self.finish()
        self.call("recover","--rollback")
        self.assertEqual(before,snapshot(self.root))
        self.finish()
        self.call("validate")

    def test_begin_with_invalid_focus_never_leaves_partial_task(self):
        path = self.root/"state"/"projects"/"demo"/"focus.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"schema_version": 1, "focus": ["invalid"]}',encoding="utf8")
        before = snapshot(self.root)
        self.begin(success=False)
        self.assertEqual(before,snapshot(self.root))
        self.assertFalse(self.task("demo","work").exists())

    def test_duplicate_candidate_in_parallel_merge_is_rejected(self):
        a = self.note("Candidate A",approve=False)
        b = self.note("Candidate B",approve=False)
        for task, candidate in (("one",a),("two",b)):
            self.begin(task)
            self.finish(task,"demo","--candidate",candidate)
        path = self.task("demo","two")
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload["candidate"] = a
        path.write_text(json.dumps(payload),encoding="utf8")
        self.assertIn("Candidate already linked",self.call("validate",success=False))

    def test_begin_and_finish_preview_leave_no_state_changes(self):
        before = snapshot(self.root)
        self.begin("preview","demo","Goal","codex","--dry-run")
        self.assertEqual(before,snapshot(self.root))
        self.begin()
        before = snapshot(self.root)
        self.finish("work","demo","--dry-run")
        self.assertEqual(before,snapshot(self.root))

    def test_old_vault_and_invalid_task_data(self):
        before=snapshot(self.root)
        self.call("status","--project","demo","--learning")
        self.assertEqual(before,snapshot(self.root))
        self.begin()
        self.task("demo","work").write_text('{"status":"bad"}',encoding="utf8")
        self.call("validate",success=False)
        self.call("context","--project","demo")
        self.begin("new",success=False)

    def test_learning_status_empty_and_default_views_are_unchanged(self):
        before = snapshot(self.root)
        out = self.call("status", "--project", "demo", "--learning")
        self.assertIn("demo: 0/7", out)
        self.assertIn("未完了タスク: 0", out)
        self.assertIn("提案: 0", out)
        self.assertIn("引き継ぎ: 0", out)
        self.assertNotIn("未完了タスク", self.call("slim", "--project", "demo"))
        self.assertEqual("No matching records.", self.call("status", "--project", "demo"))
        self.assertEqual(before, snapshot(self.root))

    def test_learning_status_lists_only_open_tasks_in_project_with_limit(self):
        with patch.dict("os.environ", {"BRAIN_TODAY": "2026-12-05"}):
            self.begin("a-review", goal="Review menus", recipient="codex")
        self.begin("b-build", goal="Build assets", recipient="claude-code")
        self.begin("c-unspecified", goal="Investigate", recipient=None)
        self.begin("closed", goal="Finished work")
        self.finish("closed")
        self.begin("unrelated", project="other", goal="Other project")
        before = snapshot(self.root)
        out = self.call("status", "--project", "demo", "--learning")
        self.assertIn("未完了タスク: 3", out)
        self.assertIn("- Review menus | codex | a-review", out)
        self.assertIn("- Build assets | claude-code | b-build", out)
        self.assertIn("- Investigate | 担当なし | c-unspecified", out)
        self.assertNotIn("Finished work", out)
        self.assertNotIn("Other project", out)
        limited = self.call("status", "--project", "demo", "--learning", "--limit", "1", "--to", "muse")
        self.assertIn("未完了タスク: 3 (表示 1/3)", limited)
        self.assertIn("| b-build", limited)
        self.assertNotIn("| a-review", limited)
        self.assertNotIn("| c-unspecified", limited)
        self.assertEqual(before, snapshot(self.root))

    def test_learning_status_combines_focus_proposal_tasks_and_handoff_routes(self):
        active = self.note("Decision criterion")
        self.pin("demo", active)
        candidate = self.note("New criterion", approve=False)
        recorded = self.call("slim", "--project", "demo", "--propose", candidate,
                             "--reason", "Verified", "--apply")
        proposal = next(line.split(": ", 1)[1] for line in recorded.splitlines()
                        if line.startswith("Proposal ID: "))
        handoff = self.handoff("Current handoff", "claude-code")
        self.handoff("Other handoff", "codex")
        self.begin("next", goal="Review handoff", recipient="codex")
        before = snapshot(self.root)
        out = self.call("status", "--project", "demo", "--learning", "--to", "claude-code")
        self.assertIn("| " + active, out)
        self.assertIn("（検証済み）を入れる（空き枠） | 理由: Verified | " + proposal, out)
        self.assertIn("- Review handoff | codex | next", out)
        row = next(line for line in out.splitlines() if handoff in line)
        self.assertEqual("- Current handoff | dots → claude-code | 次: Continue menu change | " + handoff, row)
        self.assertNotIn("Other handoff", out)
        ordinary = self.call("status", "--project", "demo", "--to", "claude-code")
        self.assertIn("Route: dots -> claude-code", ordinary)
        self.assertIn("Done: Menu partly implemented", ordinary)
        self.assertNotIn("未完了タスク", ordinary)
        self.assertEqual(before, snapshot(self.root))

    def test_learning_status_task_error_keeps_other_sections_available(self):
        focus = self.note("Visible lesson")
        self.pin("demo", focus)
        handoff = self.handoff()
        self.begin("work")
        self.task("demo", "work").write_text("{", encoding="utf8")
        before = snapshot(self.root)
        out = self.call("status", "--project", "demo", "--learning")
        self.assertIn("未完了タスクを表示できません", out)
        self.assertIn("brain validate", out)
        self.assertIn("| " + focus, out)
        self.assertIn(handoff, out)
        self.assertEqual(before, snapshot(self.root))

    def test_learning_status_scoped_tasks_survive_unrelated_corrupt_task(self):
        self.begin("local", project="demo", goal="Own work")
        self.begin("unrelated", project="other", goal="Do not show")
        self.task("other", "unrelated").write_text("{", encoding="utf8")
        before = snapshot(self.root)
        out = self.call("status", "--project", "demo", "--learning")
        self.assertIn("未完了タスク: 1", out)
        self.assertIn("| local", out)
        self.assertNotIn("unrelated", out)
        self.assertEqual(before, snapshot(self.root))

    def test_learning_status_common_has_no_task_scope(self):
        self.begin()
        before = snapshot(self.root)
        out = self.call("status", "--project", "common", "--learning")
        self.assertIn("common: 0/7", out)
        self.assertIn("未完了タスク: 対象外", out)
        self.assertNotIn("| work", out)
        self.assertEqual(before, snapshot(self.root))

    def test_shared_page_reads_the_same_before_and_inside_a_task(self):
        shared, local = self.note("Shared", "null"), self.note("Local")
        self.pin("common", shared)
        self.pin("demo", local)
        page = self.call("status", "--project", "demo", "--learning").splitlines()
        begun = self.begin().splitlines()
        self.assertEqual(page[0], begun[0])
        self.assertEqual("- Shared: Decision criterion Shared | 検証済み | 共通 | 使用 0 | 有用 0 | " + shared, page[1])
        # begin does not read other projects, so it leaves out the global count.
        self.assertEqual(page[1].replace(" | 使用 0 | 有用 0", ""), begun[1])
        self.assertEqual(page[2], begun[2])

    def test_shared_page_shows_a_swap_by_content(self):
        old, new = self.note("Old rule"), self.note("New rule", approve=False)
        self.pin("demo", old)
        self.call("slim", "--project", "demo", "--propose", new, "--remove", old,
                  "--reason", "Checked twice", "--apply")
        out = self.call("status", "--project", "demo", "--learning")
        self.assertIn("- 「Old rule」を外し、「New rule: Decision criterion New rule」（検証済み）を入れる | 理由: Checked twice | ", out)
        # A record that can no longer be read is named by ID instead of failing.
        (self.root/"inbox"/(new + ".md")).write_text("---\ntitle: x\n---\n", encoding="utf-8")
        self.assertIn(f"「Old rule」を外し、{new}を入れる",
                      self.call("status", "--project", "demo", "--learning"))

    def page(self):
        return self.call("status", "--project", "demo", "--learning")

    def test_shared_page_and_begin_keep_every_unreceived_handoff(self):
        menu = self.handoff("Menu width")
        self.assertIn(menu, self.page())
        # Approving another subject from the same sender must not hide the first.
        sound = self.handoff("Sound twice")
        out = self.page()
        self.assertIn("引き継ぎ: 2\n- Sound twice", out)
        self.assertIn("| " + menu, out)
        # Reading without an assignee, or starting without finishing, is no receipt.
        self.begin("look", recipient=None)
        self.finish("look")
        begun = self.begin()
        for ident in (menu, sound):
            self.assertIn("Handoff: " + ident, begun)
            self.assertIn(ident, self.page())
        # One that arrives while the task runs has not been read by it.
        late = self.handoff("Arrived later")
        self.finish("work", "demo", "--used", menu)
        out = self.page()
        self.assertIn("引き継ぎ: 2\n- Arrived later", out)
        self.assertIn(sound, out)
        self.assertNotIn(menu, out)
        self.assertIn(late, self.begin("next"))
        history = self.call("status", "--project", "demo")
        for ident in (menu, sound, late):
            self.assertIn(ident, history)

    def test_many_handoffs_are_listed_compactly_without_hiding_ids(self):
        handoffs = [self.handoff(f"Separate handoff {i}") for i in range(8)]
        out = self.begin("many")
        self.assertIn("引き継ぎ: 8", out)
        for ident in handoffs:
            self.assertEqual(sum(line.endswith("| " + ident) for line in out.splitlines()), 1)
        self.assertNotIn("Done: Menu partly implemented", out)
        self.assertIn("--used ID", out)

    def test_display_only_never_receives_a_handoff(self):
        menu = self.handoff("Menu width")
        sound = self.handoff("Sound twice")
        self.begin("look")
        self.finish("look")
        self.assertIn(menu, self.page())
        self.assertIn(sound, self.page())
        data = json.loads(self.task("demo", "look").read_text(encoding="utf-8"))
        self.assertEqual(data["handoffs"], [])

    def test_only_explicit_used_handoff_is_received_and_not_counted_as_lesson(self):
        menu, sound = self.handoff("Menu width"), self.handoff("Sound twice")
        lesson = self.note("Layout criterion")
        self.pin("demo", lesson)
        self.begin("menu", goal="Fix only the menu")
        self.finish("menu", "demo", "--used", menu, "--used", lesson)
        data = json.loads(self.task("demo", "menu").read_text(encoding="utf-8"))
        self.assertEqual(data["handoffs"], [menu])
        self.assertEqual(data["used"], [lesson])
        self.assertIn("未評価 1", self.stats("demo", lesson))
        self.assertNotIn(menu, self.page())
        self.assertIn(sound, self.page())
        before = snapshot(self.root)
        self.finish("menu", "demo", "--used", menu, "--used", lesson)
        self.finish("menu", "demo", "--used", sound, "--used", lesson, success=False)
        self.assertEqual(before, snapshot(self.root))

    def test_receipt_requires_approved_handoff_and_matching_assignee(self):
        menu = self.handoff("Menu width")
        wrong = self.handoff("Sound for another agent", "claude-code")
        self.call("handoff", "--project", "demo", "--agent", "dots", "--to", "codex",
                  "--title", "Unapproved", "--done", "Half", "--next", "Finish",
                  "--checks", "None", "--no-git")
        [pending] = (self.root / "inbox").glob("*.md")
        self.begin("unassigned", recipient=None)
        before = snapshot(self.root)
        self.finish("unassigned", "demo", "--used", menu, success=False)
        self.assertEqual(before, snapshot(self.root))
        self.begin("work")
        before = snapshot(self.root)
        for ident in (wrong, pending.stem):
            self.finish("work", "demo", "--used", ident, success=False)
        self.finish("work", "demo", "--used", menu, "--helped", menu,
                    "--evidence", "Used it", success=False)
        self.assertEqual(before, snapshot(self.root))
        self.assertIn("未承認", self.page())

    def test_late_approval_of_an_older_handoff_still_reaches_the_next_task(self):
        self.call("handoff", "--project", "demo", "--agent", "dots", "--to", "codex", "--title", "Older",
                  "--done", "Half", "--next", "Finish", "--checks", "None", "--no-git")
        [path] = (self.root/"inbox").glob("*.md")
        older = path.stem
        newer = self.handoff("Newer")
        self.assertIn(f"- 未承認 | Older | dots → codex | 次: Finish | {older}", self.page())
        begun = self.begin()
        self.assertIn(newer, begun)
        self.assertNotIn(older, begun)
        self.finish("work", "demo", "--used", newer)
        self.call("promote", older)
        self.assertIn("引き継ぎ: 1\n- Older", self.page())
        self.assertIn("Handoff: " + older, self.begin("next"))

    def test_ids_on_the_shared_page_can_be_recalled(self):
        lesson, shared = self.note("Lesson"), self.note("Shared", "null")
        mention = self.note("Mention", "null")
        path = self.root/"lessons"/"success"/(mention + ".md")
        path.write_text(path.read_text(encoding="utf-8").replace("テスト用の背景。", lesson), encoding="utf-8")
        handoff = self.handoff()
        self.call("handoff", "--project", "demo", "--agent", "dots", "--to", "codex", "--title", "Waiting",
                  "--done", "Half", "--next", "Finish", "--checks", "None", "--no-git")
        [path] = (self.root/"inbox").glob("*.md")
        before = snapshot(self.root)
        for ident in (lesson, shared, handoff):
            out = self.call("recall", ident, "--project", "demo")
            self.assertTrue(out.splitlines()[0].startswith("["), out)
            self.assertIn(ident, out.splitlines()[0])
        out = self.call("recall", path.stem, "--project", "demo")
        self.assertTrue(out.startswith("[未承認 / observed] " + path.stem), out)
        # Only an exact ID reaches unapproved records, and scope still applies.
        self.assertEqual("見つかりませんでした", self.call("recall", "Waiting", "--project", "demo"))
        self.assertEqual("見つかりませんでした", self.call("recall", path.stem, "--status", "active"))
        self.assertNotIn("] " + lesson, self.call("recall", lesson, "--project", "other"))
        self.assertEqual(before, snapshot(self.root))

    def test_shared_page_marks_unapproved_handoffs(self):
        self.call("handoff", "--project", "demo", "--agent", "dots", "--to", "codex", "--title", "New one",
                  "--done", "Half", "--next", "Finish", "--checks", "None", "--no-git")
        self.assertIn("- 未承認 | New one | dots → codex | 次: Finish | ",
                      self.call("status", "--project", "demo", "--learning"))
