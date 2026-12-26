"""Small, explicitly selected set of always-visible knowledge per project."""
from __future__ import annotations

import hashlib
import json
import re

from . import checks, schema, transaction
from .entry import load_all, sections, summary_line

LIMIT = 7
COMMON = "common"
EVIDENCE = {"tested": "検証済み", "sourced": "出典あり", "observed": "観測", "hypothesis": "仮説"}


def register(sub):
    parser = sub.add_parser("slim", help="Show or explicitly select up to seven lessons")
    parser.add_argument("--project", required=True)
    parser.add_argument("--add", metavar="ID", help="Include one approved record")
    parser.add_argument("--propose", metavar="ID", help="Propose one new candidate to review")
    parser.add_argument("--archive", metavar="ID", help="Archive a record without editing its original")
    parser.add_argument("--reason", help="One-line reason for archive")
    parser.add_argument("--remove", metavar="ID", help="Unpin one record (keep its source)")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--apply", action="store_true", help="Apply the reviewed selection")
    action.add_argument("--dry-run", action="store_true", help="Preview only (also the default)")


def project_slug(name):
    if not isinstance(name, str) or not schema.PROJECT_RE.fullmatch(name):
        raise ValueError("Invalid project slug")
    return name


def path_for(root, project):
    return transaction._safe(root, f"state/projects/{project_slug(project)}/focus.json")


def load_states(root, project=None):
    """Read common and the requested project, or all for validation/writes."""
    base = root / "state" / "projects"
    for parent in (base.parent, base):
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            raise ValueError("Unsafe focus directory")
    result = {}
    if not base.exists():
        return result
    names = sorted(base.iterdir()) if project is None else [
        base / name for name in dict.fromkeys((COMMON, project_slug(project)))]
    for directory in names:
        rel = f"state/projects/{directory.name}/focus.json"
        if directory.is_symlink():
            raise ValueError("Unsafe focus path: " + rel)
        if not directory.is_dir():
            continue
        if not schema.PROJECT_RE.fullmatch(directory.name):
            if (directory / "focus.json").exists():
                raise ValueError("Invalid focus project slug: " + rel)
            continue
        path = path_for(root, directory.name)
        if not path.exists():
            continue
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
            if (not isinstance(value, dict) or set(value) != {"schema_version", "focus"}
                    or type(value["schema_version"]) is not int or value["schema_version"] != 1
                    or not isinstance(value["focus"], list)):
                raise ValueError("Invalid focus format")
            seen = set()
            for row in value["focus"]:
                if (not isinstance(row, dict) or set(row) != {"id", "sha256"}
                        or not isinstance(row["id"], str)
                        or not schema.ID_RE.fullmatch(row["id"])
                        or not isinstance(row["sha256"], str)
                        or not re.fullmatch("[a-f0-9]{64}", row["sha256"])
                        or row["id"] in seen):
                    raise ValueError("Invalid focus record")
                seen.add(row["id"])
        except (OSError, ValueError) as exc:
            raise ValueError(f"{rel}: {exc}") from exc
        result[directory.name] = value["focus"]
    return result


def combined(states, project):
    """Common rows come first; an overlapping local row adds no slot."""
    groups = [(COMMON, states.get(COMMON, []))]
    if project != COMMON:
        groups.append((project, states.get(project, [])))
    result = {}
    for scope, rows in groups:
        for row in rows:
            result.setdefault(row["id"], (scope, row))
    return list(result.values())


def overflows(states):
    return {project: len(combined(states, project))
            for project in (states.keys() | {COMMON})
            if len(combined(states, project)) > LIMIT}


def record_map(entries):
    by_id = {}
    for entry in entries:
        # A duplicated ID is ambiguous, so it is never an eligible selection.
        by_id[entry.id] = None if entry.id in by_id else entry
    return by_id


def eligible(root, entry, scope):
    if (entry is None or checks.validate_entry(entry)
            or entry.meta.get("status") != "active"
            or entry.meta.get("evidence") == "hypothesis"
            or "handoff" in entry.meta["tags"]):
        return False
    project = entry.meta.get("project")
    if project is not None and (scope == COMMON or project != scope):
        return False
    try:
        return transaction._safe(root, entry.rel).is_file()
    except ValueError:
        return False


def digest(entry):
    return hashlib.sha256(entry.path.read_bytes()).hexdigest()


def unavailable(root, records, scope, row):
    entry = records.get(row["id"])
    if not eligible(root, entry, scope):
        return "使えません"
    try:
        if digest(entry) != row["sha256"]:
            return "要再承認"
    except OSError:
        return "使えません"
    return None


def display_summary(entry):
    summary = summary_line(entry.body)
    if "mistake" in entry.meta["tags"] and entry.meta["type"] == "lesson" and entry.meta["outcome"] == "failure":
        prevention = " ".join(sections(entry.body)["注意点"].split())
        return f"{summary} → {prevention}"
    return summary


def one_line(text):
    return " ".join(text.split())


def evidence(entry):
    return EVIDENCE[entry.meta["evidence"]]


def headline(entry):
    """The title and what to act on; a mistake keeps its symptom and prevention."""
    title, summary = one_line(entry.meta["title"]), display_summary(entry)
    return title if summary in ("", title) else f"{title}: {summary}"


def render(root, states, records, project, out, usage_counts=None):
    rows = combined(states, project)
    from . import loop
    try:
        local_usage, common_usage = (loop.usage(root, project) if usage_counts is None else usage_counts)
    except ValueError:
        # The knowledge list is still useful if a task record needs repair.
        local_usage = common_usage = None
    out(f"{project}: {len(rows)}/{LIMIT} いつも見る教訓")
    for scope, row in rows[:LIMIT]:
        ident = row["id"]
        shared = " | 共通" if scope == COMMON and project != COMMON else ""
        warning = unavailable(root, records, scope, row)
        if warning:
            out(f"- {warning}{shared} | {ident}")
            continue
        metrics = common_usage if scope == COMMON else local_usage
        if scope == COMMON and usage_counts is not None:
            count = ""  # The global count would need every project's tasks.
        elif metrics is None:
            count = " | 利用実績を表示できません"
        else:
            used, helped, not_helped, unrated = metrics[ident]
            count = (f" | 使用 {used} | 有用 {helped}" + (f" | 非有用 {not_helped}" if not_helped else "")
                     + (f" | 未評価 {unrated}" if unrated else ""))
        entry = records[ident]
        out(f"- {headline(entry)} | {evidence(entry)}{shared}{count} | {ident}")
    if len(rows) > LIMIT:
        out("Focus overflow; remove these or other local IDs: "
            + ", ".join(row["id"] for _, row in rows[LIMIT:]))


def show(root, project, out):
    project_slug(project)
    states = load_states(root, project)
    entries, _ = load_all(root)
    render(root, states, record_map(entries), project, out)
    from . import proposal
    proposal.show(root, project, record_map(entries), out)


def validate(root, entries):
    """State format/cap are errors; unavailable references are warnings."""
    try:
        states = load_states(root)
    except (OSError, ValueError) as exc:
        return [str(exc)], []
    errors = [f"Focus limit exceeded: {name} {count}/{LIMIT}"
              for name, count in sorted(overflows(states).items())]
    warnings = []
    records = record_map(entries)
    for scope, rows in states.items():
        for row in rows:
            problem = unavailable(root, records, scope, row)
            if problem:
                warnings.append(f"{scope}: {row['id']} | {problem}")
    return errors, warnings


def run(args, root, out):
    project = project_slug(args.project)
    if not args.add and not args.remove:
        if args.apply:
            raise ValueError("--apply requires --add or --remove")
        show(root, project, out)
        return
    for ident in (args.add, args.remove):
        if ident is not None and not schema.ID_RE.fullmatch(ident):
            raise ValueError("Invalid entry ID")

    # One writer; read and recheck the whole affected set under the existing
    # transaction lock. Preview never creates a file or acquires a write lock.
    with transaction.locked(root, not args.apply):
        states = load_states(root)
        entries, _ = load_all(root)
        records = record_map(entries)
        local = list(states.get(project, []))
        if args.remove:
            if args.remove not in {row["id"] for row in local}:
                raise ValueError("Remove a locally selected ID; for inherited rows use --project common")
            local = [row for row in local if row["id"] != args.remove]
        states[project] = local
        if args.add:
            if args.add in {row["id"] for _, row in combined(states, project)}:
                raise ValueError("Already selected")
            entry = records.get(args.add)
            if not eligible(root, entry, project):
                raise ValueError("Expected an approved, non-hypothetical, in-scope knowledge record (not a handoff)")
            local.append({"id": args.add, "sha256": digest(entry)})
        excess = overflows(states)
        # Pure removal remains possible even for a manually corrupted overflow.
        if args.add and excess:
            raise ValueError("Use one in, one out; focus limit exceeded: "
                             + ", ".join(f"{p} {n}/{LIMIT}" for p, n in sorted(excess.items())))
        data = json.dumps({"schema_version": 1, "focus": local}, indent=2) + "\n"
        transaction.apply(root, {path_for(root, project): data.encode("utf-8")}, not args.apply, out)
        out("Applied selection" if args.apply else "Preview only; a human must review and use --apply")
        if args.remove:
            out("Remove: " + args.remove + " (source retained)")
        if args.add:
            out("Add: " + args.add)
        render(root, states, records, project, out)
