"""Vaults written by published versions open with this CLI without migration.

tests/fixtures/vaults holds one synthetic vault per version, made by that
version's own code. Rebuild them with tests/fixtures/make_vaults.py.
"""
import shutil
import tempfile
from pathlib import Path
from unittest import TestCase

from brain.entry import load_all
from test_brain import run, snapshot

VAULTS = Path(__file__).parent / "fixtures" / "vaults"
VERSIONS = ("v0.4.1", "v0.5.0", "v0.6.0", "v0.7.0", "v0.8.0")


class UpgradeTest(TestCase):
    def each_vault(self, check):
        for version in VERSIONS:
            with self.subTest(version), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve() / "vault"
                shutil.copytree(VAULTS / version, root)
                ids = {entry.meta["title"]: entry.id for entry in load_all(root)[0]}
                check(tuple(map(int, version[1:].split("."))), root, ids)

    def ok(self, root, *args):
        code, out = run(root, *args)
        self.assertEqual(code, 0, f"brain {' '.join(args)}\n{out}")
        return out

    def test_reading_needs_no_migration_and_changes_nothing(self):
        self.each_vault(self.reading)

    def reading(self, version, root, ids):
        before = snapshot(root)
        self.assertIn("エラー 0 件、警告 0 件", self.ok(root, "validate"))

        status = self.ok(root, "status", "--project", "demo")
        self.assertIn("承認済みの引き継ぎ", status)
        self.assertIn("未承認の引き継ぎ", status)
        context = self.ok(root, "context", "--project", "demo", "--to", "claude-code")
        self.assertIn("承認済みの引き継ぎ", context)
        self.assertIn("表示の崩れ", context)
        self.assertNotIn("未承認の知見", context)
        self.assertIn(ids["画面幅の確認"], self.ok(root, "recall", "画面幅", "--project", "demo"))
        self.assertIn(ids["表示の崩れ"],
                      self.ok(root, "network", ids["画面幅の確認"], "--project", "demo"))

        slim = self.ok(root, "slim", "--project", "demo")
        learning = self.ok(root, "status", "--project", "demo", "--learning")
        self.assertIn("未承認の引き継ぎ", learning)
        # 0.6 to 0.8 recorded a receipt when a task showed a handoff and finished.
        self.assertEqual("承認済みの引き継ぎ" in learning, version < (0, 6, 0))
        for page in (slim, learning):
            self.assertNotIn("使えません", page)
            self.assertNotIn("要再承認", page)
            self.assertIn(f"demo: {2 if version >= (0, 5, 0) else 0}/7", page)
        if version >= (0, 6, 0):
            self.assertIn("使用 1 | 有用 1", learning)
            self.assertIn("open-task", learning)
        if version >= (0, 7, 0):
            self.assertIn("提案: 1", learning)
            self.assertIn("採用を待つ候補", learning)

        self.ok(root, "skills", "sync", "--dry-run")
        self.assertEqual(before, snapshot(root))

    def test_work_continues_in_the_old_vault(self):
        self.each_vault(self.work)

    def work(self, version, root, ids):
        lesson = ids["表示の崩れ"]
        kept = {path: digest for path, digest in snapshot(root).items() if not path.endswith(".gitkeep")}
        self.ok(root, "init")
        after = snapshot(root)
        self.assertEqual(kept, {path: after[path] for path in kept}, "init must not overwrite")

        for task in ["new-task"] + (["open-task"] if version >= (0, 6, 0) else []):
            goal = "途中の作業" if task == "open-task" else "新しい作業"
            self.ok(root, "loop", "begin", "--project", "demo", "--task", task,
                    "--goal", goal, "--to", "claude-code")
            self.ok(root, "loop", "finish", "--project", "demo", "--task", task,
                    "--checks", "確認", "--used", lesson)
        if version >= (0, 6, 0):
            # Repeating a finish recorded by the old version stays safe.
            self.ok(root, "loop", "finish", "--project", "demo", "--task", "done-task",
                    "--checks", "合成の確認", "--used", lesson, "--helped", lesson,
                    "--evidence", "合成の根拠")
        used = 3 if version >= (0, 6, 0) else 1
        if version >= (0, 5, 0):
            self.assertIn(f"使用 {used}", self.ok(root, "slim", "--project", "demo"))

        if version >= (0, 7, 0):
            proposals = root / "state" / "projects" / "demo" / "proposals"
            pending = next(path.stem for path in proposals.glob("*.json")
                           if '"pending"' in path.read_text(encoding="utf-8"))
            self.ok(root, "decide", pending, "--project", "demo", "--accept", "--apply")
            self.assertIn("demo: 3/7", self.ok(root, "slim", "--project", "demo"))
            for original in (root / "archive" / "records").glob("*.original"):
                self.ok(root, "restore", original.stem, "--apply")

        self.ok(root, "slim", "--project", "demo", "--archive", lesson,
                "--reason", "更新後の保管", "--apply")
        self.ok(root, "restore", lesson, "--apply")
        self.ok(root, "promote", ids["未承認の知見"])
        self.assertIn("エラー 0 件", self.ok(root, "validate"))
