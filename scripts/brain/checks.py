"""形式・重複・機密の検査（仕様書 5・9・13章）。LLM は使わない。"""
from __future__ import annotations

import difflib
import re
from datetime import date

from . import schema as s
from .entry import Entry, normalize_body, normalize_title, sections

SIMILAR_TITLE_RATIO = 0.85

# 機密情報の基本検査。完全な漏えい防止は保証しない（仕様書13章）。
SECRET_PATTERNS = (
    ("GitHub token", re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})")),
    ("Anthropic API key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}")),
    ("OpenAI API key", re.compile(r"\bsk-(?!ant-)(proj-)?[A-Za-z0-9_\-]{20,}")),
    ("AWS access key", re.compile(r"\b(AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("秘密鍵", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
)


def _as_date(v):
    if isinstance(v, date):
        return v
    if isinstance(v, str) and s.DATE_RE.match(v):
        try:
            return date.fromisoformat(v)
        except ValueError:
            return None
    return None


def _str_list(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)


def validate_meta(meta: dict) -> list[str]:
    errors: list[str] = []
    for k in meta:
        if k not in s.FIELDS:
            errors.append(f"知らない項目があります: {k}")
    for k in s.REQUIRED_FIELDS:
        if k not in meta:
            errors.append(f"必須項目がありません: {k}")
    if errors:
        return errors

    def check_in(key, allowed):
        if meta.get(key) not in allowed:
            errors.append(f"{key} の値が許可値ではありません: {meta.get(key)!r}（許可値: {' / '.join(allowed)}）")

    check_in("agent", s.AGENTS)
    check_in("type", s.TYPES)
    check_in("category", s.CATEGORIES)
    check_in("status", s.STATUSES)
    check_in("evidence", s.EVIDENCE)

    if not isinstance(meta.get("title"), str) or not meta["title"].strip():
        errors.append("title が空です")

    mid = meta.get("id")
    m = s.ID_RE.match(mid) if isinstance(mid, str) else None
    if not m:
        errors.append(f"id の形式が違います: {mid!r}（<type>-<YYYYMMDD>-<agent>-<英数小文字6桁>）")
    else:
        if m.group(1) != meta.get("type"):
            errors.append(f"id の type 部分（{m.group(1)}）が type（{meta.get('type')}）と一致しません")
        if m.group(3) != meta.get("agent"):
            errors.append(f"id の agent 部分（{m.group(3)}）が agent（{meta.get('agent')}）と一致しません")

    if meta.get("type") == "lesson":
        check_in("outcome", s.OUTCOMES)
    elif meta.get("outcome") is not None:
        errors.append("outcome は type が lesson のときだけ書けます")

    project = meta.get("project")
    if project is not None and not (isinstance(project, str) and s.PROJECT_RE.match(project)):
        errors.append(f"project は英数小文字とハイフンだけで書きます: {project!r}")

    created, updated = _as_date(meta.get("created")), _as_date(meta.get("updated"))
    if created is None:
        errors.append(f"created は YYYY-MM-DD で書きます: {meta.get('created')!r}")
    if updated is None:
        errors.append(f"updated は YYYY-MM-DD で書きます: {meta.get('updated')!r}")
    if created and updated and updated < created:
        errors.append("updated が created より前です")
    ra = meta.get("review_after")
    if ra is not None and _as_date(ra) is None:
        errors.append(f"review_after は YYYY-MM-DD か null で書きます: {ra!r}")

    tags = meta.get("tags")
    if not (isinstance(tags, list) and _str_list(tags)):
        errors.append("tags は文字列のリストで書きます（空なら []）")
    sources = meta.get("sources")
    if not (isinstance(sources, list) and _str_list(sources)):
        errors.append("sources は文字列のリストで書きます（空なら []）")
    elif meta.get("evidence") == "sourced" and not sources:
        errors.append("evidence が sourced のときは sources に出典を書きます")
    related = meta.get("related")
    if not (isinstance(related, list) and all(isinstance(x, str) and s.ID_RE.match(x) for x in related)):
        errors.append("related は知見の id のリストで書きます（空なら []）")
    return errors


def validate_body(body: str) -> list[str]:
    errors = []
    secs = sections(body)
    for name in s.SECTIONS:
        if name not in secs:
            errors.append(f"本文に見出し「## {name}」がありません")
        elif not secs[name].strip():
            errors.append(f"本文の「## {name}」が空です")
    return errors


def validate_location(rel: str, meta: dict) -> list[str]:
    """ファイル名と置き場所が id・status・type と合っているか。"""
    errors = []
    parts = rel.split("/")
    folder, name = "/".join(parts[:-1]), parts[-1]
    if meta.get("id") and name != f"{meta['id']}.md":
        errors.append(f"ファイル名は {meta['id']}.md にします（今は {name}）")
    try:
        want = s.expected_dir(meta)
    except KeyError:
        return errors
    if folder != want:
        errors.append(f"status={meta.get('status')} / type={meta.get('type')} の知見は {want}/ に置きます（今は {folder or '.'}/）")
    return errors


def scan_secrets(text: str) -> list[str]:
    return [name for name, pat in SECRET_PATTERNS if pat.search(text)]


def validate_entry(e: Entry) -> list[str]:
    errors = validate_meta(e.meta) + validate_body(e.body) + validate_location(e.rel, e.meta)
    for name in scan_secrets(e.text):
        errors.append(f"機密情報らしい文字列があります（{name}）")
    return errors


def dedup(entries: list[Entry]) -> tuple[list[str], list[str]]:
    """全知見の重複。(エラー, 警告) を返す。"""
    errors, warnings = [], []
    by_id: dict[str, list[str]] = {}
    by_body: dict[str, list[Entry]] = {}
    for e in entries:
        by_id.setdefault(e.id, []).append(e.rel)
        by_body.setdefault(normalize_body(e.body), []).append(e)
    for i, rels in sorted(by_id.items()):
        if i and len(rels) > 1:
            errors.append(f"id が重複しています: {i}（{', '.join(rels)}）")
    for group in by_body.values():
        ids = sorted({e.id for e in group})
        if len(ids) > 1:
            errors.append(f"本文が同じ知見があります: {', '.join(ids)}")
    warnings.extend(title_warnings(entries))
    return errors, warnings


def title_warnings(entries: list[Entry], only: Entry | None = None) -> list[str]:
    out = []
    items = [(e, normalize_title(e.meta.get("title", ""))) for e in entries]
    targets = [(only, normalize_title(only.meta.get("title", "")))] if only else items
    seen = set()
    for a, ta in targets:
        for b, tb in items:
            if a is b or a.id == b.id or not ta or not tb:
                continue
            key = tuple(sorted((a.id, b.id)))
            if key in seen:
                continue
            seen.add(key)
            if ta == tb:
                out.append(f"タイトルが同じ知見があります: {key[0]} / {key[1]}（統合候補）")
            elif difflib.SequenceMatcher(None, ta, tb).ratio() >= SIMILAR_TITLE_RATIO:
                out.append(f"タイトルが似ている知見があります: {key[0]} / {key[1]}（統合候補）")
    return out


def dedup_new(new: Entry, existing: list[Entry]) -> tuple[list[str], list[str], list[str]]:
    """これから登録する知見と既存の知見の重複。(エラー, 警告, 同じプロジェクトの知見) を返す。"""
    errors = []
    for e in existing:
        if e.id == new.id:
            errors.append(f"同じ id の知見がすでにあります: {e.rel}（上書きしません）")
        elif normalize_body(e.body) == normalize_body(new.body):
            errors.append(f"本文が同じ知見がすでにあります: {e.id}（{e.rel}）")
    warnings = title_warnings(existing, only=new)
    project = new.meta.get("project")
    same_project = sorted(
        f"{e.id}  {e.meta.get('title', '')}" for e in existing if project and e.meta.get("project") == project
    )
    return errors, warnings, same_project
