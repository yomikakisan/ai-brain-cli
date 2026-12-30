"""python -m brain <コマンド>"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date
from pathlib import Path

from . import commands as c, transfer, skills, transaction, focus, loop, archive, proposal, network
from .entry import ParseError
from . import schema as s


READING = ("status", "context", "search", "recall", "validate", "dedup", "network", "slim")


def default_root() -> Path:
    env = os.environ.get("BRAIN_ROOT")
    return Path(env).resolve() if env else Path.cwd() / ".brain"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="brain", description="AI Brain の管理コマンド")
    p.add_argument("--root", type=Path, default=None, help="リポジトリのルート（既定: ./.brain）")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("init", help="初期ディレクトリと雛形を作る（既存ファイルは上書きしない）")
    sp.add_argument("--dry-run", action="store_true")

    sp.add_argument("--hooks", action="store_true", help="Enable main branch guard in a dedicated Git vault")
    transfer.register(sub)
    focus.register(sub)
    loop.register(sub)
    archive.register(sub)
    proposal.register(sub)
    network.register(sub)
    sp = sub.add_parser("add", aliases=["remember"], help="知見を inbox に candidate として登録する")
    g = sp.add_mutually_exclusive_group(required=True)
    g.add_argument("--draft", type=Path, help="Orca（Claude Code・Codex）が書いた下書きファイル")
    g.add_argument("--from", dest="from_file", type=Path, help="Dots・Muse が出力した Markdown ファイル")
    sp.add_argument("--agent", choices=s.ADD_AGENTS, help="--draft のときに必須")
    sp.add_argument("--dry-run", action="store_true")

    sp = sub.add_parser("search", aliases=["recall"], help="キーワード・タグ検索")
    sp.add_argument("terms", nargs="*", help="キーワードまたはID（複数ならすべて含むもの）")
    sp.add_argument("--status", choices=s.STATUSES, help="既定は active。IDを指定したときは未承認も探す")
    sp.add_argument("--limit", type=int, default=5)
    sp.add_argument("--category", choices=s.CATEGORIES)
    sp.add_argument("--tag")
    sp.add_argument("--project")

    sub.add_parser("validate", help="形式・必須項目・許可値・重複・機密の検査")
    sub.add_parser("dedup", help="重複候補の検出")

    sp = sub.add_parser("index", help="INDEX.md を作り直す")
    sp.add_argument("--dry-run", action="store_true")

    sp = sub.add_parser("promote", help="candidate を active にして昇格先へ移す")
    sp.add_argument("id")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--skill", help="Include this record in a named skill")
    sp = sub.add_parser("skills", help="Refresh selected skill references")
    sp.add_argument("action", choices=["sync"])
    sp.add_argument("--dry-run", action="store_true")
    sp = sub.add_parser("recover", help="Rollback interrupted vault update")
    sp.add_argument("--rollback", required=True, action="store_true")
    sp.add_argument("--dry-run", action="store_true")
    return p


def main(argv: list[str] | None = None, out=None) -> int:
    if out is None:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
            sys.stderr.reconfigure(encoding="utf-8")
        except AttributeError:
            pass
        out = print
    args = build_parser().parse_args(argv)
    root = (args.root.resolve() if args.root else default_root())
    today = date.fromisoformat(os.environ["BRAIN_TODAY"]) if os.environ.get("BRAIN_TODAY") else date.today()
    try:
        if any((root / folder).is_symlink() for folder in (*s.ENTRY_DIRS, "templates", ".githooks")):
            raise c.BrainError("Symlinked vault directories are unsupported")
        if args.cmd in READING and not getattr(args, "apply", False):
            if not root.is_dir():
                raise c.BrainError([f"知見の保存場所がありません: {root}",
                                    "--root か BRAIN_ROOT で正しい場所を指定します。新しく作るなら brain init を実行します"])
            transaction.check_idle(root)  # Commands that save wait for the lock instead.
        if args.cmd in transfer.COMMANDS:
            transfer.run(args, root, today, out)
        elif args.cmd == "loop":
            loop.run(args, root, today, out)
        elif args.cmd == "network":
            network.run(args, root, out)
        elif args.cmd == "slim":
            if args.propose:
                proposal.propose(args, root, today, out)
            elif args.archive:
                archive.run_archive(args, root, today, out)
            else:
                if args.reason:
                    raise ValueError("--reason requires --archive or --propose")
                focus.run(args, root, out)
        elif args.cmd == "decide":
            proposal.decide(args, root, today, out)
        elif args.cmd == "restore":
            archive.run_restore(args, root, out)
        elif args.cmd == "init":
            with transaction.locked(root, args.dry_run):
                c.cmd_init(root, args.dry_run, out, args.hooks)
        elif args.cmd in ("add", "remember"):
            if args.draft and not args.agent:
                raise c.BrainError("--draft のときは --agent（claude-code / codex）を指定します")
            if args.from_file and args.agent:
                raise c.BrainError("--from のときは --agent を指定しません（ファイルの agent を使います）")
            c.cmd_add(root, args.draft or args.from_file, args.agent, bool(args.from_file), today, args.dry_run, out)
        elif args.cmd in ("search", "recall"):
            c.cmd_search(root, args.terms, args.status, args.limit, args.category, args.tag, args.project, out)
        elif args.cmd == "validate":
            return 0 if c.cmd_validate(root, out) else 1
        elif args.cmd == "dedup":
            return 0 if c.cmd_dedup(root, out) else 1
        elif args.cmd == "index":
            with transaction.locked(root, args.dry_run):
                c.cmd_index(root, args.dry_run, out)
        elif args.cmd == "promote":
            with transaction.locked(root, args.dry_run):
                c.cmd_promote(root, args.id, today, args.dry_run, out, args.skill)
        elif args.cmd == "skills":
            with transaction.locked(root, args.dry_run):
                changes = skills.plan(root)
                transaction.apply(root, {path: content.encode("utf-8") for path, content in changes.items()},
                                  args.dry_run, out)
                if not args.dry_run:
                    for path in changes:
                        out(str(path))
        elif args.cmd == "recover":
            with transaction.locked(root, args.dry_run, recovering=True):
                transaction.recover(root, args.dry_run, out)
    except (OSError, ValueError, ParseError) as error:
        out(str(error))
        return 1
    except c.BrainError as e:
        for line in e.lines:
            out(line)
        return 1
    return 0
