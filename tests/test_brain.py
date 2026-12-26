"""brain の自動テスト（仕様書17章の完成条件のうち、手元で確かめられるもの）。"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from brain.cli import main

TODAY = "2026-12-06"

LESSON = """---
title: {title}
type: lesson
outcome: success
category: game
project: demo-game
evidence: {evidence}
tags: [mvp]
sources: []
related: []
---
# {title}

## 要点
{point}

## 背景
テスト用の背景。

## 根拠・検証結果
テスト用の根拠。

## 活用方法
テスト用の活用方法。

## 注意点
テスト用の注意点。
"""


def run(root: Path, *args: str) -> tuple[int, str]:
    lines: list[str] = []
    code = main(["--root", str(root), *args], out=lambda s="": lines.append(str(s)))
    return code, "\n".join(lines)


def snapshot(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*")) if p.is_file() and ".git" not in p.relative_to(root).parts
    }


class BrainTest(unittest.TestCase):
    def setUp(self):
        os.environ["BRAIN_TODAY"] = TODAY
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.root = self.tmp / "repo"
        self.root.mkdir()
        code, out = run(self.root, "init")
        self.assertEqual(code, 0, out)

    def tearDown(self):
        os.environ.pop("BRAIN_TODAY", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name: str, text: str, encoding="utf-8") -> Path:
        p = self.tmp / name
        p.write_text(text, encoding=encoding)
        return p

    def add_draft(self, title="短時間ゲームの開発手順", point="小さく作って早く遊ぶ。", evidence="tested",
                  agent="claude-code") -> tuple[int, str]:
        f = self.write(f"draft-{abs(hash((title, point)))}.md", LESSON.format(title=title, point=point, evidence=evidence))
        return run(self.root, "add", "--draft", str(f), "--agent", agent)

    def inbox_ids(self) -> list[str]:
        return sorted(p.stem for p in (self.root / "inbox").glob("*.md"))

    # 17-9
    def test_init_twice_changes_nothing(self):
        before = snapshot(self.root)
        code, out = run(self.root, "init")
        self.assertEqual(code, 0)
        self.assertEqual(before, snapshot(self.root))
        for d in ("inbox", "knowledge/game", "lessons/success", "archive", "templates"):
            self.assertTrue((self.root / d).is_dir(), d)
        self.assertTrue((self.root / "AGENTS.md").is_file())
        self.assertTrue((self.root / "templates/knowledge-entry.md").is_file())

    # 17-1, 17-2（ローカル部分）
    def test_add_promote_search(self):
        code, out = self.add_draft()
        self.assertEqual(code, 0, out)
        [eid] = self.inbox_ids()
        self.assertRegex(eid, r"^lesson-20261206-claude-code-[a-z0-9]{6}$")
        added = (self.root / "inbox" / f"{eid}.md").read_text(encoding="utf-8")
        self.assertIn(f"created: {TODAY}\nupdated: {TODAY}\n", added)  # &id001 の参照で書かない
        self.assertNotIn("&id", added)
        self.assertEqual(run(self.root, "validate")[0], 0)

        code, out = run(self.root, "search", "ゲーム")
        self.assertIn("見つかりませんでした", out)  # candidate は既定では出ない
        code, out = run(self.root, "search", "ゲーム", "--status", "candidate")
        self.assertIn(eid, out)

        code, out = run(self.root, "promote", eid)
        self.assertEqual(code, 0, out)
        dest = self.root / "lessons/success" / f"{eid}.md"
        self.assertTrue(dest.is_file())
        self.assertFalse((self.root / "inbox" / f"{eid}.md").exists())
        self.assertIn("status: active", dest.read_text(encoding="utf-8"))
        self.assertIn(f"created: {TODAY}\nupdated: {TODAY}\n", dest.read_text(encoding="utf-8"))

        code, out = run(self.root, "search", "ゲーム")
        self.assertIn(eid, out)
        self.assertIn("[tested]", out)
        self.assertEqual(run(self.root, "validate")[0], 0)

    # 17-3（取り込みの仕組み。実際の Dots・Muse の出力ではない）
    def test_import_from_dots_and_muse(self):
        for agent in ("dots", "muse"):
            text = LESSON.format(title=f"{agent} の知見", point=f"{agent} の要点。", evidence="observed")
            text = text.replace("title:", f"agent: {agent}\nid:\nstatus:\ncreated:\nupdated:\ntitle:", 1)
            # Windows のメモ帳で保存したような BOM と CRLF
            f = self.write(f"{agent}.md", text.replace("\n", "\r\n"), encoding="utf-8-sig")
            code, out = run(self.root, "add", "--from", str(f))
            self.assertEqual(code, 0, out)
        ids = self.inbox_ids()
        self.assertEqual(len(ids), 2)
        texts = [(self.root / "inbox" / f"{i}.md").read_text(encoding="utf-8") for i in ids]
        self.assertTrue(any("agent: dots" in t for t in texts))
        self.assertTrue(any("agent: muse" in t for t in texts))
        self.assertTrue(all("status: candidate" in t for t in texts))
        self.assertTrue(any("dots の知見" in t for t in texts))  # 日本語がそのまま書かれる
        self.assertEqual(run(self.root, "validate")[0], 0)

    def test_from_rejects_other_agents(self):
        text = LESSON.format(title="x", point="y", evidence="tested").replace("title:", "agent: codex\ntitle:", 1)
        code, out = run(self.root, "add", "--from", str(self.write("x.md", text)))
        self.assertEqual(code, 1)
        self.assertEqual(self.inbox_ids(), [])

    # 17-4
    def test_index_shows_evidence(self):
        for ev, point in (("hypothesis", "仮説の要点。"), ("tested", "検証済みの要点。")):
            code, out = self.add_draft(title=f"共通語 {ev}", point=point, evidence=ev)
            self.assertEqual(code, 0, out)
        for eid in self.inbox_ids():
            self.assertEqual(run(self.root, "promote", eid)[0], 0)
        self.assertEqual(run(self.root, "index")[0], 0)
        index = (self.root / "INDEX.md").read_text(encoding="utf-8")
        self.assertIn("| hypothesis |", index)
        self.assertIn("| tested |", index)
        code, out = run(self.root, "search", "共通語")
        self.assertIn("[hypothesis]", out)
        self.assertIn("[tested]", out)
        # 何度作り直しても同じ内容
        run(self.root, "index")
        self.assertEqual(index, (self.root / "INDEX.md").read_text(encoding="utf-8"))

    # 17-5
    def test_duplicate_body_rejected(self):
        self.assertEqual(self.add_draft(title="一つ目", point="同じ要点。")[0], 0)
        # 別のエージェントが同じ本文を出す → 拒否
        f = self.write("dup.md", LESSON.format(title="一つ目", point="同じ要点。", evidence="tested"))
        code, out = run(self.root, "add", "--draft", str(f), "--agent", "codex")
        self.assertEqual(code, 1, out)
        self.assertIn("本文が同じ", out)

    # 17-6
    def test_invalid_rejected(self):
        bad_value = LESSON.format(title="x", point="y", evidence="maybe")
        code, out = run(self.root, "add", "--draft", str(self.write("a.md", bad_value)), "--agent", "codex")
        self.assertEqual(code, 1)
        self.assertIn("evidence", out)
        missing = LESSON.format(title="x", point="y", evidence="tested").replace("category: game\n", "")
        code, out = run(self.root, "add", "--draft", str(self.write("b.md", missing)), "--agent", "codex")
        self.assertEqual(code, 1)
        self.assertIn("category", out)
        no_section = LESSON.format(title="x", point="y", evidence="tested").replace("## 注意点", "## その他")
        code, out = run(self.root, "add", "--draft", str(self.write("c.md", no_section)), "--agent", "codex")
        self.assertEqual(code, 1)
        self.assertIn("注意点", out)
        self.assertEqual(self.inbox_ids(), [])

        # 手で置かれた不正なファイルは validate が拒否する
        (self.root / "knowledge/game/broken.md").write_text("---\ntitle: x\n---\n本文\n", encoding="utf-8")
        code, out = run(self.root, "validate")
        self.assertEqual(code, 1)
        self.assertIn("必須項目がありません", out)

    def test_wrong_location_rejected(self):
        self.assertEqual(self.add_draft()[0], 0)
        [eid] = self.inbox_ids()
        (self.root / "inbox" / f"{eid}.md").rename(self.root / "knowledge/game" / f"{eid}.md")
        code, out = run(self.root, "validate")
        self.assertEqual(code, 1)
        self.assertIn("inbox/", out)

    def test_secret_rejected(self):
        point = "キーは ghp_" + "a" * 36 + " です。"
        code, out = self.add_draft(point=point)
        self.assertEqual(code, 1)
        self.assertIn("GitHub token", out)
        self.assertEqual(self.inbox_ids(), [])

    # 17-11
    def test_failed_add_leaves_nothing_and_same_id_retry_works(self):
        text = LESSON.format(title="再提出", point="y", evidence="sourced")  # sourced なのに sources が空
        text = text.replace("title:", "agent: muse\nid: lesson-20261206-muse-abc123\ntitle:", 1)
        f = self.write("retry.md", text)
        before = snapshot(self.root)
        code, out = run(self.root, "add", "--from", str(f))
        self.assertEqual(code, 1)
        self.assertIn("sources", out)
        self.assertEqual(before, snapshot(self.root))
        f.write_text(text.replace("sources: []", "sources: [https://example.com/doc]"), encoding="utf-8")
        code, out = run(self.root, "add", "--from", str(f))
        self.assertEqual(code, 0, out)
        self.assertEqual(self.inbox_ids(), ["lesson-20261206-muse-abc123"])
        # 同じ id でもう一度 → 上書きせず拒否
        code, out = run(self.root, "add", "--from", str(f))
        self.assertEqual(code, 1)
        self.assertIn("同じ id", out)

    def test_similar_title_warns(self):
        self.assertEqual(self.add_draft(title="短時間ゲームの開発手順", point="一。")[0], 0)
        code, out = self.add_draft(title="短時間ゲームの開発手順まとめ", point="二。")
        self.assertEqual(code, 0, out)
        self.assertIn("統合候補", out)

    def test_dry_run_writes_nothing(self):
        f = self.write("d.md", LESSON.format(title="x", point="y", evidence="tested"))
        before = snapshot(self.root)
        code, out = run(self.root, "add", "--draft", str(f), "--agent", "codex", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(before, snapshot(self.root))


@unittest.skipUnless(shutil.which("git"), "git がない")
class PrePushHookTest(unittest.TestCase):
    """17-10：main への push は拒否され、作業ブランチへの push は通る。"""

    def git(self, cwd: Path, *args: str, check=True) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
            cwd=cwd, capture_output=True, text=True, encoding="utf-8", check=check,
        )

    def test_push_to_main_blocked(self):
        tmp = Path(tempfile.mkdtemp()).resolve()
        try:
            remote = tmp / "remote.git"
            self.git(tmp, "init", "--bare", "-b", "main", str(remote))
            work = tmp / "work"
            self.git(tmp, "clone", str(remote), str(work))
            self.git(work, "switch", "-c", "main", check=False)
            os.environ["BRAIN_TODAY"] = TODAY
            try:
                code, out = run(work, "init", "--hooks")
            finally:
                os.environ.pop("BRAIN_TODAY", None)
            self.assertEqual(code, 0, out)
            self.assertEqual(self.git(work, "config", "core.hooksPath").stdout.strip(), ".githooks")
            self.git(work, "add", "-A")
            self.git(work, "commit", "-m", "init")
            for target in ("main", "HEAD:main", "HEAD:refs/heads/main"):
                r = self.git(work, "push", "origin", target, check=False)
                self.assertNotEqual(r.returncode, 0, f"{target}: {r.stderr}")
                self.assertIn("main へ直接 push できません", r.stderr)
            r = self.git(work, "push", "origin", "HEAD:refs/heads/brain/test", check=False)
            self.assertEqual(r.returncode, 0, r.stderr)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
