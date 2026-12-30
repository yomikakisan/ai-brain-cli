"""Reversible archival of unmodified note bytes under the existing journal."""
from __future__ import annotations

import hashlib
import json
from datetime import date

from . import checks, commands, focus, schema, skills, transaction
from .entry import load_all, Entry, parse_text, ParseError, entry_paths


def paths(root, ident):
    if not isinstance(ident, str) or not schema.ID_RE.fullmatch(ident):
        raise ValueError("Invalid entry ID")
    return tuple(transaction._safe(root, f"archive/records/{ident}.{suffix}")
                 for suffix in ("original", "json"))


def reason_line(reason):
    if (not isinstance(reason, str) or not reason.strip() or
            len(reason) > 500 or len(reason.splitlines()) != 1 or checks.scan_secrets(reason)):
        raise ValueError("Expected a short, non-secret one-line reason")
    return reason.strip()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def reserved_ids(root):
    base = root/"archive"/"records"
    if base.is_symlink() or (base.exists() and not base.is_dir()):
        raise ValueError("Unsafe archive path")
    return {p.stem for p in base.iterdir() if p.suffix in (".original", ".json")} if base.exists() else set()


def archive_changes(root, entry, states, today, reason):
    """Plan an archive and remove every focus reference to the archived ID."""
    if checks.validate_entry(entry) or entry.meta["status"] not in ("active", "candidate"):
        raise ValueError("Expected valid active or candidate record")
    src = transaction._safe(root, entry.rel)
    original, meta = paths(root, entry.id)
    if original.exists() or meta.exists():
        raise ValueError("Archive ID already exists")
    raw = src.read_bytes()
    change = {original: raw, meta: json_bytes({
        "schema_version": 1, "original": entry.rel, "sha256": hashlib.sha256(raw).hexdigest(),
        "archived_on": today.isoformat(), "reason": reason_line(reason),
    }), src: None}
    affected = []
    for project, rows in states.items():
        if any(row["id"] == entry.id for row in rows):
            states[project] = [row for row in rows if row["id"] != entry.id]
            change[focus.path_for(root, project)] = json_bytes({"schema_version": 1, "focus": states[project]})
            affected.append(project)
    return change, affected


def read_archive(root, ident):
    src, meta = paths(root, ident)
    if not src.is_file() or not meta.is_file():
        raise ValueError(f"Missing archive pair: {ident}")
    info = json.loads(meta.read_text(encoding="utf-8"))
    if (not isinstance(info, dict) or set(info) != {"schema_version", "original", "sha256", "archived_on", "reason"}
            or type(info["schema_version"]) is not int or info["schema_version"] != 1):
        raise ValueError("Invalid archive metadata")
    reason_line(info["reason"])
    if not isinstance(info["archived_on"], str):
        raise ValueError("Invalid archive date")
    date.fromisoformat(info["archived_on"])
    raw = src.read_bytes()
    if hashlib.sha256(raw).hexdigest() != info["sha256"]:
        raise ValueError("Archive content changed")
    if not isinstance(info["original"], str) or not transaction._allowed(info["original"]):
        raise ValueError("Invalid archive destination")
    dest = transaction._safe(root, info["original"])
    text = raw.decode("utf-8-sig").replace("\r\n","\n").replace("\r","\n")
    front, body = parse_text(text)
    entry = Entry(dest, info["original"], front, body, text)
    if entry.id != ident or front.get("status") not in ("active","candidate") or checks.validate_entry(entry):
        raise ValueError("Invalid archived original")
    return entry, raw, src, meta, info


def validate(root, entries):
    errors = []
    try:
        ids = reserved_ids(root)
    except (ValueError, OSError) as exc:
        return [str(exc)]
    live = {e.id for e in entries}
    for ident in sorted(ids):
        try:
            read_archive(root, ident)
            if ident in live:
                raise ValueError("Archive ID collides with current record")
        except (ValueError, OSError, TypeError, ParseError) as exc:
            errors.append(f"archive/records/{ident}: {exc}")
    return errors


def run_archive(args, root, today, out):
    project = focus.project_slug(args.project)
    if args.add or args.remove or not args.reason:
        raise ValueError("--archive requires --reason, without --add/--remove")
    with transaction.locked(root, not args.apply):
        records, failures = load_all(root)
        entry = focus.record_map(records).get(args.archive)
        if entry is None or checks.validate_entry(entry) or entry.meta.get("status") != "active" or "handoff" in entry.meta["tags"]:
            raise ValueError("Expected an approved non-handoff record")
        scope = entry.meta.get("project") or focus.COMMON
        if scope != project:
            raise ValueError("Archive shared records with --project common; otherwise specify their project")
        states = focus.load_states(root)
        changes, affected = archive_changes(root, entry, states, today, args.reason)
        if any(t.startswith("skill=") for t in entry.meta["tags"]):
            changes.update({p: v.encode("utf-8") for p,v in skills.plan(root, exclude={entry.id}).items()})
        changes.update(commands.index_change(root, exclude={entry.id}))
        out(f"Archive: {entry.id} | {args.reason} | affected focus: {', '.join(affected) or 'none'}")
        transaction.apply(root, changes, not args.apply, out)
        out("Archived" if args.apply else "Preview only; a human must review and use --apply")


def register(sub):
    parser = sub.add_parser("restore", help="Restore archived original bytes; preview by default")
    parser.add_argument("id")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true")
    group.add_argument("--dry-run", action="store_true")


def run_restore(args, root, out):
    with transaction.locked(root, not args.apply):
        entry, raw, src, meta, info = read_archive(root, args.id)
        records, failures = load_all(root)
        if entry.path.exists() or any(e.id == entry.id for e in records) or any(p.stem == entry.id for p in entry_paths(root)):
            raise ValueError("Restore destination or ID already exists")
        changes = {entry.path: raw, src: None, meta: None}
        if entry.meta["status"] == "active" and any(t.startswith("skill=") for t in entry.meta["tags"]):
            changes.update({p: v.encode("utf-8") for p,v in skills.plan(root, entry).items()})
        changes.update(commands.index_change(root, entry))
        out(f"Restore: {entry.id} | {info['archived_on']} | {info['reason']} | {entry.rel}")
        transaction.apply(root, changes, not args.apply, out)
        out("Restored (not pinned)" if args.apply else "Preview only; a human must review and use --apply")
