"""brain の各コマンド（仕様書12章）。"""
from __future__ import annotations

import secrets
import shutil
import string
import subprocess
from datetime import date
from pathlib import Path

from . import checks, skills, transaction, focus
from . import schema as s
from .entry import Entry, ParseError, dump_text, load_all, parse_text, read_text, summary, summary_line

DEFAULTS = Path(__file__).parent / "defaults"
# 雛形ファイル（パッケージ内の名前 → リポジトリ内の置き場所）
DEFAULT_FILES = {
    "README.md": "README.md",
    "AGENTS.md": "AGENTS.md",
    "knowledge-entry.md": "templates/knowledge-entry.md",
    "CLAUDE.md": "CLAUDE.md",
    "pre-push": ".githooks/pre-push",
    "gitignore": ".gitignore",
    "gitattributes": ".gitattributes",
}
INIT_DIRS = (
    "inbox", *(f"knowledge/{c}" for c in s.CATEGORIES), "prompts", "workflows",
    *(f"lessons/{o}" for o in s.OUTCOMES), "projects", "decisions", "profile", "agents",
    "templates", "scripts", "tests", "archive",
)


class BrainError(Exception):
    """利用者に見せるエラー（複数行可）。"""

    def __init__(self, lines):
        self.lines = [lines] if isinstance(lines, str) else list(lines)
        super().__init__("\n".join(self.lines))


def _write(path: Path, text: str) -> None:
    # Generated files must be either completely present or still absent/old
    # if init or index is stopped before the replacement.
    transaction._atomic_write(path, text.encode("utf-8"))


# ---- init ----

def cmd_init(root: Path, dry_run: bool, out, hooks=False) -> None:
    actions = []
    for d in INIT_DIRS:
        p = root / d
        if not p.is_dir():
            actions.append(("mkdir", p))
    for src, dst in DEFAULT_FILES.items():
        if src == "pre-push" and not hooks:
            continue
        if not (root / dst).exists():
            actions.append(("file", root / dst, DEFAULTS / src))
    if not (root / "INDEX.md").exists():
        actions.append(("index", root / "INDEX.md"))
    if dry_run:
        for a in actions:
            out(f"[dry-run] 作成: {a[1].relative_to(root).as_posix()}")
    else:
        for a in actions:
            if a[0] == "mkdir":
                a[1].mkdir(parents=True, exist_ok=True)
            elif a[0] == "file":
                _write(a[1], a[2].read_text(encoding="utf-8"))
                if a[1].name == "pre-push":
                    a[1].chmod(0o755)
            out(f"作成: {a[1].relative_to(root).as_posix()}")
        # 空のディレクトリも git に残す
        for d in INIT_DIRS:
            p = root / d
            if not any(p.iterdir()):
                (p / ".gitkeep").touch()
        if any(a[0] == "index" for a in actions):
            entries, _ = load_all(root)
            _write(root / "INDEX.md", render_index(entries))
    if not actions:
        out("作成するものはありません（すでに初期化済み）")
    if hooks:
        _set_hooks_path(root, dry_run, out)


def _set_hooks_path(root: Path, dry_run: bool, out) -> None:
    """main への直接 push を止めるフックを有効にする（仕様書13章）。"""
    if not (root / ".git").exists():
        return
    cur = subprocess.run(["git", "-C", str(root), "config", "--get", "core.hooksPath"],
                         capture_output=True, text=True)
    if cur.stdout.strip():
        return
    if dry_run:
        out("[dry-run] git config core.hooksPath .githooks")
        return
    subprocess.run(["git", "-C", str(root), "config", "core.hooksPath", ".githooks"], check=True)
    out("設定: git config core.hooksPath .githooks（main への直接 push を止める）")


# ---- add ----

def _new_id(meta: dict, today: date, existing_ids: set[str]) -> str:
    alphabet = string.ascii_lowercase + string.digits
    while True:
        rand = "".join(secrets.choice(alphabet) for _ in range(6))
        i = f"{meta.get('type')}-{today:%Y%m%d}-{meta.get('agent')}-{rand}"
        if i not in existing_ids:
            return i


def cmd_add(root: Path, file: Path, agent: str | None, imported: bool, today: date,
            dry_run: bool, out) -> Path:
    """下書き（--draft）または Dots・Muse の出力（--from）を inbox に candidate として登録する。
    検査に全部通ったときだけファイルを作る。失敗時は何も変更しない。"""
    try:
        meta, body = parse_text(read_text(file))
    except (ParseError, UnicodeDecodeError, OSError) as e:
        raise BrainError(f"{file} を読めません: {e}")

    if imported:
        if meta.get("agent") not in s.IMPORT_AGENTS:
            raise BrainError(f"--from で取り込めるのは agent が dots か muse の知見だけです（今は {meta.get('agent')!r}）")
    else:
        if agent not in s.ADD_AGENTS:
            raise BrainError(f"--agent は {' / '.join(s.ADD_AGENTS)} のどれかを指定します")
        meta["agent"] = agent

    return add_record(root, meta, body, today, dry_run, out)


def add_record(root, meta, body, today, dry_run, out):
    # Check for duplicates and write under one lock, or two agents both pass.
    with transaction.locked(root, dry_run):
        return _add_record(root, meta, body, today, dry_run, out)


def _add_record(root, meta, body, today, dry_run, out):
    existing, failures = load_all(root)
    from . import archive
    existing_ids = {e.id for e in existing} | archive.reserved_ids(root)
    if not meta.get("id"):
        meta["id"] = _new_id(meta, today, existing_ids)
    if meta["id"] in archive.reserved_ids(root):
        raise BrainError("Record ID is reserved by archive")
    meta["status"] = "candidate"
    meta["created"] = today
    meta["updated"] = today
    for k in ("project", "review_after"):
        meta.setdefault(k, None)
    if meta.get("type") != "lesson" and "outcome" in meta and meta["outcome"] is None:
        del meta["outcome"]

    text = dump_text(meta, body)
    meta2, body2 = parse_text(text)
    rel = f"inbox/{meta2['id']}.md"
    entry = Entry(path=root / rel, rel=rel, meta=meta2, body=body2, text=text)

    errors = checks.validate_entry(entry)
    from .transfer import handoff_route
    # Checked metadata only: the one exception is a handoff that names its recipient.
    if (not errors and meta2.get("project") == focus.COMMON
            and not ("handoff" in meta2["tags"] and handoff_route(entry))):
        errors.append("common は作品名に使えません。共通の知見は下書きに project: null と書いて remember で登録します")
    dup_errors, warnings, same_project = checks.dedup_new(entry, existing)
    errors += dup_errors
    if entry.path.exists() and not dup_errors:
        errors.append(f"{rel} がすでにあります（上書きしません）")
    if errors:
        raise BrainError(["登録しませんでした（ファイルは作っていません）:"] + [f"  - {x}" for x in errors])

    for w in warnings:
        out(f"警告: {w}")
    if same_project:
        out(f"同じプロジェクト（{meta2.get('project')}）の知見:")
        for line in same_project:
            out(f"  {line}")
    if dry_run:
        out(f"[dry-run] 作成: {rel}")
    else:
        transaction.apply(root, {entry.path: text.encode("utf-8")}, False, out)
        out(f"作成: {rel}")
    return entry.path


# ---- promote ----

def plan_promotion(root: Path, entry_id: str, today: date, skill=None):
    if not s.ID_RE.fullmatch(entry_id):
        raise BrainError("Invalid entry ID")
    from . import archive
    if entry_id in archive.reserved_ids(root):
        raise BrainError("Record ID is reserved by archive")
    src = root / "inbox" / f"{entry_id}.md"
    if not src.is_file():
        raise BrainError(f"inbox/{entry_id}.md がありません")
    meta, body = parse_text(read_text(src))
    if meta.get("status") != "candidate":
        raise BrainError(f"{entry_id} の status が candidate ではありません（{meta.get('status')!r}）")
    if checks.validate_meta(meta) or meta["id"] != entry_id:
        raise BrainError("Invalid metadata")
    # Selection requires an explicit reviewer action, never a draft tag.
    meta["tags"] = [t for t in meta["tags"] if not t.startswith("skill=")]
    if skill is not None:
        if not s.PROJECT_RE.fullmatch(skill) or len(skill) > 64 or meta["evidence"] == "hypothesis":
            raise BrainError("Expected a valid skill slug and non-hypothetical evidence")
        meta["tags"].append("skill=" + skill)
    meta["status"] = "active"
    meta["updated"] = today
    text = dump_text(meta, body)
    meta2, body2 = parse_text(text)
    rel = f"{s.dest_dir(meta2)}/{entry_id}.md"
    entry = Entry(path=root / rel, rel=rel, meta=meta2, body=body2, text=text)
    errors = checks.validate_entry(entry)
    if entry.path.exists():
        errors.append(f"{rel} がすでにあります")
    if errors:
        raise BrainError(["昇格しませんでした:"] + [f"  - {x}" for x in errors])
    changes = skills.plan(root, entry) if skill else {}
    pending = {entry.path: text.encode("utf-8"), src: None}
    pending.update({path: content.encode("utf-8") for path, content in changes.items()})
    return entry, pending


def cmd_promote(root: Path, entry_id: str, today: date, dry_run: bool, out, skill=None) -> Path:
    entry, pending = plan_promotion(root, entry_id, today, skill)
    pending.update(index_change(root, entry))
    transaction.apply(root, pending, dry_run, out)
    out(("[dry-run] " if dry_run else "") + f"移動: inbox/{entry_id}.md → {entry.rel}（status: active）")
    if not dry_run:
        for path in pending:
            if path not in (entry.path, root / "inbox" / f"{entry_id}.md"):
                out(str(path))
    return entry.path


# ---- validate / dedup ----

def cmd_validate(root: Path, out) -> bool:
    entries, failures = load_all(root)
    problems = [f"{rel}: {why}" for rel, why in failures]
    for e in entries:
        problems += [f"{e.rel}: {x}" for x in checks.validate_entry(e)]
    # 知見以外の Markdown（profile など）も機密検査だけ行う
    known = {e.path for e in entries}
    for p in sorted(root.rglob("*.md")):
        if p in known or any(part.startswith(".") for part in p.relative_to(root).parts):
            continue
        try:
            text = p.read_text(encoding="utf-8-sig")
        except (UnicodeDecodeError, OSError):
            continue
        problems += [f"{p.relative_to(root).as_posix()}: 機密情報らしい文字列があります（{n}）"
                     for n in checks.scan_secrets(text)]
    dup_errors, warnings = checks.dedup(entries)
    problems += dup_errors
    focus_errors, focus_warnings = focus.validate(root, entries)
    problems += focus_errors
    warnings += focus_warnings
    from . import loop
    problems += loop.validate(root)
    from . import archive
    problems += archive.validate(root, entries)
    from . import proposal
    problems += proposal.validate(root)
    for w in warnings:
        out(f"警告: {w}")
    for x in problems:
        out(f"エラー: {x}")
    out(f"知見 {len(entries) + len(failures)} 件を検査、エラー {len(problems)} 件、警告 {len(warnings)} 件")
    return not problems


def cmd_dedup(root: Path, out) -> bool:
    entries, _ = load_all(root)
    errors, warnings = checks.dedup(entries)
    for x in errors:
        out(f"エラー: {x}")
    for w in warnings:
        out(f"警告: {w}")
    if not errors and not warnings:
        out("重複候補はありません")
    return not errors


# ---- search ----

def search(root: Path, terms: list[str], status: str | None = "active", limit: int = 5,
           category: str | None = None, tag: str | None = None, project: str | None = None) -> list[Entry]:
    from unicodedata import normalize

    entries, _ = load_all(root)
    terms = [normalize("NFKC", t).casefold() for t in terms if t.strip()]
    hits = []
    for e in entries:
        m = e.meta
        # The shared page also lists unapproved IDs, so an exact ID may name one.
        named = e.id in terms
        if m.get("status") != (status or "active") and not (
                named and status is None and m.get("status") == "candidate"):
            continue
        if category and m.get("category") != category:
            continue
        if tag and tag not in (m.get("tags") or []):
            continue
        if project and m.get("project") != project:
            shared = (m.get("project") is None and m.get("status") == "active"
                      and "handoff" not in (m.get("tags") or []))
            if not shared:
                continue
        hay = normalize("NFKC", " ".join(str(x) for x in (
            m.get("title", ""), m.get("category", ""), " ".join(m.get("tags") or []),
            m.get("project") or "", e.body, m.get("updated", ""), m.get("status", ""),
        ))).casefold()
        if all(t == e.id or t in hay for t in terms):
            hits.append(e)
    hits.sort(key=lambda e: e.id)
    hits.sort(key=lambda e: str(e.meta.get("updated", "")), reverse=True)
    hits.sort(key=lambda e: e.id not in terms)
    return hits[:limit]


def cmd_search(root: Path, terms, status, limit, category, tag, project, out) -> None:
    hits = search(root, terms, status, limit, category, tag, project)
    if not hits:
        out("見つかりませんでした")
        return
    for e in hits:
        m = e.meta
        state = "未承認 / " if m.get("status") == "candidate" and status is None else ""
        out(f"[{state}{m.get('evidence')}] {e.id}  更新 {m.get('updated')}")
        out(f"  {m.get('title')}")
        out(f"  要点: {summary_line(e.body)}")
        out(f"  {e.rel}")


# ---- index ----

def _cell(v) -> str:
    return str(v).replace("|", "\\|").replace("\r\n", " ").replace("\r", " ").replace("\n", " ").strip()


def render_index(entries: list[Entry]) -> str:
    """active の知見の一覧。同じ知見からは常に同じ内容になる（日時を書かない）。"""
    lines = [
        "# INDEX",
        "",
        "このファイルは `python -m brain index` で作り直す。手で編集しない。",
        "",
        "有効（active）な知見の一覧。根拠: tested=実行して検証済み / sourced=出典あり / observed=観測した事実 / hypothesis=未検証の仮説",
        "",
    ]
    active = [e for e in entries if e.meta.get("status") == "active"]
    if not active:
        lines += ["まだ有効な知見はありません。", ""]
    for cat in s.CATEGORIES:
        group = sorted((e for e in active if e.meta.get("category") == cat), key=lambda e: (e.id, e.rel))
        if not group:
            continue
        lines += [f"## {cat}", "", "| ID | タイトル | 根拠 | 更新日 | 要点 |", "|---|---|---|---|---|"]
        for e in group:
            m = e.meta
            lines.append(f"| [{e.id}]({e.rel}) | {_cell(m.get('title'))} | {_cell(m.get('evidence'))} "
                         f"| {_cell(m.get('updated'))} | {_cell(summary_line(e.body))} |")
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def index_change(root: Path, pending: Entry | None = None, exclude=()) -> dict[Path, bytes]:
    """INDEX.md as it will be once pending is saved and the excluded IDs are gone."""
    entries = [e for e in load_all(root)[0] if e.id not in exclude]
    return {root / "INDEX.md": render_index(entries + ([pending] if pending else [])).encode("utf-8")}


def cmd_index(root: Path, dry_run: bool, out) -> None:
    entries, _ = load_all(root)
    text = render_index(entries)
    path = root / "INDEX.md"
    old = path.read_text(encoding="utf-8") if path.exists() else None
    if old == text:
        out("INDEX.md は最新です")
        return
    if dry_run:
        out("[dry-run] INDEX.md を更新します")
        out(text)
        return
    _write(path, text)
    out("INDEX.md を更新しました")
