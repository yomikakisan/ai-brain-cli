"""Rebuild tests/fixtures/vaults with the CLI of each past version.

Run from a full clone: python tests/fixtures/make_vaults.py
Each vault is made only through the commands that version had, with synthetic
data. IDs and timestamps change on every run, so commit a rebuild as a whole.
"""
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

# 0.5.0 was never tagged; this is the commit that set the version.
VERSIONS = {"v0.4.1": "v0.4.1", "v0.5.0": "7fc177e", "v0.6.0": "v0.6.0",
            "v0.7.0": "v0.7.0", "v0.8.0": "v0.8.0"}
HERE = Path(__file__).resolve().parent

DRAFT = """---
title: {title}
type: lesson
outcome: success
category: development
project: {project}
evidence: tested
tags: []
sources: []
related: [{related}]
---
# {title}

## 要点
{title}を確かめる。

## 背景
合成データ。

## 根拠・検証結果
合成データ。

## 活用方法
合成データ。

## 注意点
合成データ。
"""


def build(version, ref, work):
    source = work / "source"
    archive = subprocess.run(["git", "-C", str(HERE.parents[1]), "archive", "--format=tar", ref + ":scripts"],
                             check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        tar.extractall(source, filter="data")
    vault = work / "vault"
    env = dict(os.environ, PYTHONPATH=str(source), PYTHONUTF8="1", BRAIN_TODAY="2026-12-01")

    def brain(*args):
        done = subprocess.run([sys.executable, "-m", "brain", "--root", str(vault), *args],
                              cwd=work, env=env, capture_output=True, encoding="utf-8")
        if done.returncode:
            raise SystemExit(f"{version}: brain {' '.join(args)}\n{done.stdout}{done.stderr}")
        return done.stdout

    def created(*args):
        return re.search(r"inbox/(\S+)\.md", brain(*args)).group(1)

    def draft(title, project="demo", related=""):
        file = work / "draft.md"
        file.write_text(DRAFT.format(title=title, project=project, related=related),
                        encoding="utf-8", newline="\n")
        return created("remember", "--draft", str(file), "--agent", "codex")

    def mistake(title):
        return created("mistake", "--project", "demo", "--agent", "codex", "--title", title,
                       "--symptom", title + "の症状", "--cause", "合成の原因", "--fix", "合成の対処",
                       "--prevent", title + "の防ぎ方", "--checks", "合成の確認")

    def handoff(title, to):
        return created("handoff", "--project", "demo", "--agent", "codex", "--to", to, "--no-git",
                       "--title", title, "--done", "合成の完了", "--checks", "合成の確認", "--next", title + "の続き")

    number = tuple(map(int, version[1:].split(".")))
    brain("init")
    first = mistake("表示の崩れ")
    brain("promote", first)
    second = draft("画面幅の確認", related=first)
    brain("promote", second, "--skill", "ui-review")
    shared = draft("説明書を先に読む", project="null")
    brain("promote", shared)
    draft("未承認の知見")
    brain("promote", handoff("承認済みの引き継ぎ", "claude-code"))
    handoff("未承認の引き継ぎ", "muse")

    if number >= (0, 5, 0):
        brain("slim", "--project", "demo", "--add", first, "--apply")
        brain("slim", "--project", "common", "--add", shared, "--apply")
    if number >= (0, 6, 0):
        brain("loop", "begin", "--project", "demo", "--task", "done-task", "--goal", "終えた作業", "--to", "claude-code")
        brain("loop", "finish", "--project", "demo", "--task", "done-task", "--checks", "合成の確認",
              "--used", first, "--helped", first, "--evidence", "合成の根拠")
        brain("loop", "begin", "--project", "demo", "--task", "open-task", "--goal", "途中の作業", "--to", "codex")
    if number >= (0, 7, 0):
        old = draft("古い手順")
        brain("promote", old)
        brain("slim", "--project", "demo", "--archive", old, "--reason", "合成の理由", "--apply")
        rejected = draft("却下する候補")
        brain("slim", "--project", "demo", "--propose", rejected, "--reason", "合成の理由", "--apply")
        proposal = next((vault / "state/projects/demo/proposals").glob("*.json")).stem
        brain("decide", proposal, "--project", "demo", "--reject", "--apply")
        waiting = draft("採用を待つ候補")
        brain("slim", "--project", "demo", "--propose", waiting, "--reason", "合成の理由", "--apply")
    brain("validate")

    target = HERE / "vaults" / version
    shutil.rmtree(target, ignore_errors=True)
    # The vault's own Git files would change how this repository stores it.
    shutil.copytree(vault, target, ignore=shutil.ignore_patterns(".gitignore", ".gitattributes", ".githooks"))
    print(version, "->", target)


if __name__ == "__main__":
    for version, ref in VERSIONS.items():
        with tempfile.TemporaryDirectory() as work:
            build(version, ref, Path(work))
