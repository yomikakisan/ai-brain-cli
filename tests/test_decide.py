"""Human review of one proposal; never silently change approved notes."""
from unittest import TestCase
from unittest.mock import patch
import test_slim
from test_brain import snapshot
from brain import transaction

class DecideTest(TestCase):
    setUp = test_slim.SlimTest.setUp
    tearDown = test_slim.SlimTest.tearDown
    write = test_slim.SlimTest.write
    call = test_slim.SlimTest.call
    note = test_slim.SlimTest.note
    focus = test_slim.SlimTest.focus
    slim = test_slim.SlimTest.slim
    apply = test_slim.SlimTest.apply

    def suggest(self, ident, remove=None, apply=True, success=True):
        out = self.slim("demo","--propose",ident,"--reason","New verified criterion",
                         *(["--remove",remove] if remove else []),
                         *(["--apply"] if apply else []),success=success)
        if apply and success:
            self.__dict__.setdefault("proposals", {})[ident] = next(line.split(": ",1)[1] for line in out.splitlines() if line.startswith("Proposal ID: "))
        return out

    def decide(self, ident, *args, apply=True, success=True):
        return self.call("decide",self.proposals[ident],"--project","demo",*args,
                         *(["--apply"] if apply else []),success=success)

    def test_empty_slot_and_readonly_preview(self):
        new=self.note("New criterion",approve=False)
        before=snapshot(self.root)
        self.suggest(new,apply=False)
        self.assertEqual(before,snapshot(self.root))
        self.suggest(new)
        pending=snapshot(self.root)
        self.assertIn("提案: 1\n- 「New criterion",self.slim())
        self.assertIn("を入れる（空き枠） | 理由: ",self.call("status","--project","demo","--learning"))
        self.assertTrue((self.root/"inbox"/(new+".md")).exists())
        self.decide(new,"--accept",apply=False)
        self.assertEqual(pending,snapshot(self.root))
        self.decide(new,"--accept")
        self.assertIn("demo: 1/7",self.slim())
        self.assertIn(new,self.call("recall","--project","demo"))
        self.call("validate")
        after=snapshot(self.root)
        self.decide(new,"--accept",success=False)
        self.assertEqual(after,snapshot(self.root))

    def test_full_list_alternative_swap_and_archive(self):
        old=[self.note(f"Criterion {i}") for i in range(7)]
        for ident in old:self.apply("demo","--add",ident)
        new=self.note("New criterion",approve=False)
        self.suggest(new,success=False)
        self.suggest(new,old[0])
        self.decide(new,"--remove",old[1])
        view=self.slim()
        self.assertIn("7/7",view)
        self.assertIn(old[0],view)
        self.assertNotIn(old[1],view)
        self.assertIn(new,view)
        self.assertNotIn(old[1],self.call("recall","--project","demo","--limit","20"))
        self.call("restore",old[1],"--apply")
        self.assertNotIn(old[1],self.slim())
        self.call("validate")

    def test_stale_candidate_or_focus_refuses_and_reject_can_close(self):
        old=self.note("Old")
        new=self.note("New",approve=False)
        self.suggest(new)
        self.apply("demo","--add",old)
        before=snapshot(self.root)
        self.decide(new,"--accept",success=False)
        self.assertEqual(before,snapshot(self.root))
        self.decide(new,"--reject")
        self.assertIn(old,self.slim())
        self.assertTrue((self.root/"inbox"/(new+".md")).exists())
        self.call("validate")

    def test_pending_max_one_and_changed_candidate(self):
        new=self.note("New",approve=False)
        other=self.note("Another",approve=False)
        self.suggest(new)
        self.suggest(other,success=False)
        path=self.root/"inbox"/(new+".md")
        path.write_text(path.read_text(encoding="utf-8").replace("Decision criterion","Changed criterion"), encoding="utf-8")
        before=snapshot(self.root)
        self.decide(new,"--accept",success=False)
        self.assertEqual(before,snapshot(self.root))
        self.decide(new,"--reject")
        self.assertTrue(path.exists())
        self.suggest(new)

    def test_interruption_rolls_back_candidate_focus_proposal(self):
        new=self.note("New",approve=False)
        self.suggest(new)
        before=snapshot(self.root)
        real=transaction._set
        def interrupt(path,data):
            real(path,data)
            raise KeyboardInterrupt()
        with patch.object(transaction,"_set",side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):self.decide(new,"--accept")
        self.call("recover","--rollback")
        self.assertEqual(before,snapshot(self.root))
        self.decide(new,"--accept")
        self.call("validate")

    def test_common_replacement_removes_duplicate_local_reference(self):
        old=self.note("Shared old","null")
        self.apply("common","--add",old)
        # Manually selected in demo before promotion to common in an older branch.
        self.focus("demo").parent.mkdir(parents=True,exist_ok=True)
        self.focus("demo").write_bytes(self.focus("common").read_bytes())
        for i in range(6):
            self.apply("demo","--add",self.note(f"Local {i}"))
        new=self.note("Shared new","null",approve=False)
        out=self.slim("common","--propose",new,"--remove",old,"--reason","New shared criterion","--apply")
        prop=next(line.split(": ",1)[1] for line in out.splitlines() if line.startswith("Proposal ID: "))
        self.call("decide",prop,"--project","common","--accept","--apply")
        self.assertIn("demo: 7/7",self.slim())
        self.assertNotIn(old,self.slim())
        self.assertIn(new,self.slim())
        self.call("validate")

    def test_shared_local_unpin_does_not_archive_for_others(self):
        shared=self.note("Shared","null")
        self.apply("demo","--add",shared)
        self.apply("other","--add",shared)
        new=self.note("New",approve=False)
        self.suggest(new,shared)
        self.decide(new,"--accept")
        self.assertNotIn(shared,self.slim())
        self.assertIn(shared,self.slim("other"))
        self.assertIn(shared,self.call("recall","--project","demo"))
        self.call("validate")

    def test_end_to_end_finished_task_and_history(self):
        previous=self.note("Old lesson")
        self.apply("demo","--add",previous)
        self.call("loop","begin","--project","demo","--task","one","--goal","Review")
        new=self.note("New lesson",approve=False)
        self.call("loop","finish","--project","demo","--task","one","--checks","Passed",
                  "--used",previous,"--helped",previous,"--evidence","Verified bug",
                  "--candidate",new)
        self.suggest(new,previous)
        self.decide(new,"--accept")
        self.assertIn(new,self.call("loop","begin","--project","demo","--task","two","--goal","Review"))
        self.call("loop","finish","--project","demo","--task","two","--checks","Passed","--used",new)
        self.call("restore",previous,"--apply")
        self.apply("demo","--add",previous)
        self.assertIn("使用 1 | 有用 1",next(line for line in self.slim().splitlines() if line.endswith("| "+previous)))
        self.call("validate")

    def test_applied_decision_ends_with_the_new_list(self):
        old=self.note("Old rule")
        self.apply("demo","--add",old)
        new=self.note("New rule",approve=False)
        self.suggest(new,old)
        preview=self.decide(new,"--accept",apply=False)
        self.assertTrue(preview.startswith("demo: 1/7"),preview)
        self.assertIn("- Old rule",preview)
        applied=self.decide(new,"--accept")
        self.assertIn("Decision applied\ndemo: 1/7",applied)
        self.assertIn("- New rule",applied)
        self.assertNotIn("- Old rule",applied)

    def test_changed_selected_source_is_stale_even_same_focus_json(self):
        old=self.note("Original")
        self.apply("demo","--add",old)
        new=self.note("New",approve=False)
        self.suggest(new,old)
        path=self.root/"lessons"/"success"/(old+".md")
        path.write_text(path.read_text(encoding="utf-8").replace("Decision criterion","Edited criterion"), encoding="utf-8")
        before=snapshot(self.root)
        self.decide(new,"--accept",success=False)
        self.assertEqual(before,snapshot(self.root))
        self.decide(new,"--reject")
        self.assertTrue(path.exists())
        self.assertIn(old,self.slim())

    def test_finish_accepts_archived_approved_used_and_counts_after_restore(self):
        old = self.note("Old used lesson")
        self.apply("demo","--add",old)
        common = self.note("Shared used lesson","null")
        self.apply("common","--add",common)
        self.call("loop","begin","--project","demo","--task","two","--goal","Work")
        new = self.note("New lesson",approve=False)
        self.suggest(new,old)
        self.decide(new,"--accept")
        self.slim("common","--archive",common,"--reason","Old shared note","--apply")
        self.call("loop","finish","--project","demo","--task","two","--checks","Checked","--used",old,"--used",common)
        # An archived record is not shown; restoring it must reveal actual historical use.
        self.call("restore",old,"--apply")
        self.apply("demo","--add",old)
        self.call("restore",common,"--apply")
        self.apply("common","--add",common)
        for ident in (old,common):
            self.assertIn("使用 1 | 有用 0",next(line for line in self.slim().splitlines() if line.endswith("| "+ident)))
        self.call("validate")

    def test_finish_accepts_candidate_promoted_during_task(self):
        self.call("loop","begin","--project","demo","--task","two","--goal","Work")
        new = self.note("New candidate",approve=False)
        self.suggest(new)
        self.decide(new,"--accept")
        self.call("loop","finish","--project","demo","--task","two","--checks","Checked","--candidate",new)
        self.call("validate")
        from brain import loop
        self.assertEqual(new,loop.load_tasks(self.root,"demo")["demo"]["two"]["candidate"])

    def test_finish_rejects_unapproved_archived_and_other_project(self):
        new = self.note("Rejected candidate",approve=False)
        self.suggest(new)
        self.decide(new,"--reject")
        self.assertFalse((self.root/"inbox"/(new+".md")).exists())
        other = self.note("Other lesson","other")
        self.slim("other","--archive",other,"--reason","Old","--apply")
        self.call("loop","begin","--project","demo","--task","two","--goal","Work")
        before = snapshot(self.root)
        for ident in (new,other):
            self.call("loop","finish","--project","demo","--task","two","--checks","Checked","--used",ident,success=False)
            self.assertEqual(before,snapshot(self.root))
        self.call("validate")

    def test_reject_stale_focus_allows_same_candidate_reproposal(self):
        old = self.note("Another lesson")
        new = self.note("New candidate",approve=False)
        self.suggest(new)
        self.apply("demo","--add",old)
        self.decide(new,"--accept",success=False)
        self.decide(new,"--reject")
        self.suggest(new)
        self.decide(new,"--accept")
        self.assertIn(new,self.slim())
        self.call("validate")

    def test_empty_alternative_id_is_rejected_without_any_file_changes(self):
        first, second = [self.note(label) for label in ("Lesson A","Lesson B")]
        for ident in (first,second):
            self.apply("demo","--add",ident)
        new = self.note("New candidate",approve=False)
        self.suggest(new,first)
        before = snapshot(self.root)
        self.decide(new,"--remove","",success=False)
        self.assertEqual(before,snapshot(self.root))
        self.decide(new,"--remove","invalid",success=False)
        self.assertEqual(before,snapshot(self.root))

    def test_validate_names_a_broken_proposal_file(self):
        new=self.note("New",approve=False)
        self.suggest(new)
        rel="state/projects/demo/proposals/"+self.proposals[new]+".json"
        for text in ("{broken", '{"schema_version": 1}'):
            (self.root/rel).write_text(text,encoding="utf-8")
            self.assertIn(rel,self.call("validate",success=False))
