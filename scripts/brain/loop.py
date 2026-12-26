"""Record a real task once, then report actual use of approved knowledge."""
from __future__ import annotations

from collections import defaultdict
from datetime import date
import json

from . import checks, focus, schema, transaction, transfer
from .entry import ParseError, load_all, sections

FIELDS = {"schema_version", "goal", "to", "status", "started_on", "finished_on",
          "checks", "used", "helped", "not_helped", "evidence", "candidate", "handoffs"}


def register(sub):
    parser = sub.add_parser("loop", help="Record a task and the lessons that actually helped")
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("begin", "finish"):
        p = actions.add_parser(action)
        p.add_argument("--project", required=True)
        p.add_argument("--task", required=True)
        p.add_argument("--dry-run", action="store_true")
        if action == "begin":
            p.add_argument("--goal", required=True)
            p.add_argument("--to", choices=schema.AGENTS)
        else:
            p.add_argument("--checks", required=True)
            for name in ("used", "helped", "not-helped", "candidate"):
                p.add_argument("--" + name, action="append", default=[], metavar="ID")
            p.add_argument("--evidence")


def line(text, required=True):
    if text is None and not required:
        return None
    if not isinstance(text, str) or not text.strip() or len(text.splitlines()) != 1:
        raise ValueError("Use non-empty single-line task values")
    if checks.scan_secrets(text):
        raise ValueError("Task text contains a possible secret")
    return text.strip()


def ids(values):
    if not isinstance(values, list) or not all(
            isinstance(v, str) and schema.ID_RE.fullmatch(v) for v in values):
        raise ValueError("Invalid task entry ID")
    return sorted(set(values))


def task_path(root, project, task):
    project, task = focus.project_slug(project), focus.project_slug(task)
    if project == focus.COMMON:
        raise ValueError("Use the actual project, not the common selection")
    return transaction._safe(root, f"state/projects/{project}/tasks/{task}.json")


def validate_record(value):
    if (not isinstance(value, dict) or set(value) != FIELDS
            or type(value["schema_version"]) is not int or value["schema_version"] != 1
            or value["status"] not in ("started", "finished")
            or value["to"] not in (*schema.AGENTS, None)):
        raise ValueError("Invalid task format")
    line(value["goal"])
    started = date.fromisoformat(value["started_on"])
    if started.isoformat() != value["started_on"]:
        raise ValueError("Invalid task start date")
    for key in ("used", "helped", "not_helped", "handoffs"):
        if len(ids(value[key])) != len(value[key]):
            raise ValueError("Duplicate task IDs")
    used, helped, not_helped = (set(value[key]) for key in ("used", "helped", "not_helped"))
    if not (helped | not_helped) <= used or helped & not_helped:
        raise ValueError("Helpful/not helpful must be distinct subsets of used IDs")
    candidate = value["candidate"]
    if candidate is not None:
        ids([candidate])
    if value["status"] == "started":
        if (any(value[key] is not None for key in ("finished_on", "checks", "evidence", "candidate"))
                or used or helped or not_helped):
            raise ValueError("Unfinished task contains completion data")
    else:
        finished = date.fromisoformat(value["finished_on"])
        if finished.isoformat() != value["finished_on"] or finished < started:
            raise ValueError("Invalid task finish date")
        line(value["checks"])
        line(value["evidence"], bool(helped))
    return value


def load_tasks(root, project=None):
    """Read one project for work, all projects only for global inspection."""
    base = root / "state" / "projects"
    for directory in (base.parent, base):
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise ValueError("Unsafe task directory")
    result = defaultdict(dict)
    if not base.exists():
        return result
    directories = sorted(base.iterdir()) if project is None else [base / focus.project_slug(project)]
    for project in directories:
        if project.is_symlink():
            raise ValueError("Unsafe project directory")
        if not project.is_dir():
            continue
        directory = project / "tasks"
        if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
            raise ValueError("Unsafe task directory")
        if not directory.exists():
            continue
        for file in sorted(directory.glob("*.json")):
            try:
                path = task_path(root, project.name, file.stem)
                value = validate_record(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError, TypeError) as exc:
                detail = str(exc)
                if checks.scan_secrets(detail):
                    detail = "possible secret in task data"
                raise ValueError(f"Invalid task: {project.name}/{file.stem}: {detail}") from exc
            result[project.name][file.stem] = value
    return result


def validate(root):
    try:
        states = load_tasks(root)
    except (OSError, ValueError) as exc:
        return [str(exc)]
    seen, duplicates = set(), set()
    for group in states.values():
        for task in group.values():
            candidate = task["candidate"]
            if candidate is not None:
                if candidate in seen:
                    duplicates.add(candidate)
                seen.add(candidate)
    return ["Candidate already linked to multiple tasks: " + ident for ident in sorted(duplicates)]


def usage(root, project, scoped_tasks=None):
    local, common = defaultdict(lambda: [0, 0, 0, 0]), defaultdict(lambda: [0, 0, 0, 0])
    states = load_tasks(root) if scoped_tasks is None else scoped_tasks
    for scope, tasks in states.items():
        for task in tasks.values():
            if task["status"] != "finished":
                continue
            for ident in task["used"]:
                index = (1 if ident in task["helped"] else
                         2 if ident in task["not_helped"] else 3)
                common[ident][0] += 1
                common[ident][index] += 1
                if scope == project:
                    local[ident][0] += 1
                    local[ident][index] += 1
    # Do not present a project-only subtotal as the global common count.
    return local, common if scoped_tasks is None else None


def show_open_tasks(root, project, limit, out):
    """Read-only, project-scoped overview of actual unfinished tasks."""
    if project == focus.COMMON:
        out("未完了タスク: 対象外（commonは共通知見枠）")
        return
    try:
        tasks = load_tasks(root, project)[project]
    except (OSError, ValueError, TypeError) as exc:
        out(f"未完了タスクを表示できません: {exc}。brain validateで確認してください")
        return
    opened = sorted((ident, value) for ident, value in tasks.items()
                    if value["status"] == "started")
    # The record stores a date, not a timestamp. Use the ID as a stable tie-breaker.
    opened.sort(key=lambda item: item[1]["started_on"], reverse=True)
    count = len(opened)
    suffix = f" (表示 {limit}/{count})" if count > limit else ""
    out(f"未完了タスク: {count}{suffix}")
    for ident, value in opened[:limit]:
        out(f"- {focus.one_line(value['goal'])} | {value['to'] or '担当なし'} | {ident}")


def safe_record(root, entry):
    if entry is None:
        return False
    try:
        return transaction._safe(root, entry.rel).is_file()
    except ValueError:
        return False


def scoped_record(root, records, ident, project, status):
    entry = records.get(ident)
    return (safe_record(root, entry) and not checks.validate_entry(entry)
            and entry.meta["status"] == status
            and entry.meta.get("project") in (None, project)
            and "handoff" not in entry.meta["tags"])


def used_record(root, records, ident, project):
    if scoped_record(root, records, ident, project, "active"):
        return True
    # A task may finish after another reviewer archived a lesson it used.
    # Never treat an archived unapproved candidate as approved knowledge.
    if ident in records:
        return False
    from . import archive
    try:
        entry, _, _, _, _ = archive.read_archive(root, ident)
        return (not entry.path.exists()
                and entry.meta["status"] == "active"
                and entry.meta.get("project") in (None, project)
                and "handoff" not in entry.meta["tags"])
    except (OSError, ValueError, TypeError, ParseError):
        return False


def handoff_valid(root, entry, project, recipient=None, status="active"):
    return (safe_record(root, entry) and not checks.validate_entry(entry)
            and entry.meta["status"] == status and entry.meta.get("project") == project
            and "handoff" in entry.meta["tags"]
            and (recipient is None or "to-" + recipient in entry.meta["tags"]))


def latest_handoffs(root, entries, project, recipient=None):
    latest = {}
    for entry in entries:
        if not handoff_valid(root, entry, project, recipient):
            continue
        route = transfer.handoff_route(entry)
        if route is not None and (route not in latest or
                transfer.recorded_order(entry) > transfer.recorded_order(latest[route])):
            latest[route] = entry
    return sorted(latest.values(), key=lambda entry: (
        str(entry.meta["updated"]),
        next((t for t in entry.meta["tags"] if t.startswith("utc-")), ""),
        entry.id), reverse=True)


def unreceived_handoffs(root, entries, project, recipient, received):
    """Every approved handoff no finished, assigned task has read, newest first.

    The page and begin share this, so what a person sees is what an agent gets.
    """
    return sorted((entry for entry in entries
                   if handoff_valid(root, entry, project, recipient) and entry.id not in received),
                  key=transfer.recorded_order, reverse=True)


def received_handoffs(project_tasks):
    """Handoffs an assigned task explicitly used and finished with."""
    return {ident for t in project_tasks.values()
            if t["status"] == "finished" and t["to"] is not None
            for ident in t["handoffs"]}


def show_open_handoffs(root, entries, project, recipient, limit, out):
    """What still needs a reader: unapproved ones first, then unreceived ones."""
    waiting = [entry for entry in entries
               if handoff_valid(root, entry, project, recipient, "candidate")]
    waiting.sort(key=transfer.recorded_order, reverse=True)
    try:
        received = received_handoffs(load_tasks(root, project)[project])
    except (OSError, ValueError, TypeError):
        received = set()  # The task section already reports the broken record.
    rows = [(entry, "未承認 | ") for entry in waiting]
    rows += [(entry, "") for entry in unreceived_handoffs(root, entries, project, recipient, received)]
    out(f"引き継ぎ: {len(rows)}" + (f" (表示 {limit}/{len(rows)})" if len(rows) > limit else ""))
    for entry, state in rows[:limit]:
        out(handoff_row(entry, state))


def handoff_row(entry, state=""):
    route = transfer.handoff_route(entry)
    direction = f"{route[1]} → {route[2]}" if route else "宛先不明"
    following = focus.one_line(sections(entry.body)[schema.SECTIONS[3]])
    return f"- {state}{focus.one_line(entry.meta['title'])} | {direction} | 次: {following} | {entry.id}"


def show_handoff(entry, out):
    out("Handoff: " + entry.id + " | " + " ".join(entry.meta["title"].split()))
    values = sections(entry.body)
    for label, key in zip(("Done", "Route", "Checks", "Next", "Blockers"), schema.SECTIONS):
        out(f"{label}: {values[key]}")


def show_handoffs(entries, out):
    # Keep the same compact rows as status when the backlog exceeds its
    # usual five rows. Do not hide any ID or automatically mark it received.
    if len(entries) > 5:
        out(f"引き継ぎ: {len(entries)}")
        for entry in entries:
            out(handoff_row(entry))
        out("Details: brain recall ID")
    else:
        for entry in entries:
            show_handoff(entry, out)


def store(root, project, task, value, dry, out):
    validate_record(value)
    data = (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
    transaction.apply(root, {task_path(root, project, task): data}, dry, out)


def begin(args, root, today, tasks, records, out):
    project, task = args.project, args.task
    project_tasks = tasks[project]
    focus_states = focus.load_states(root, project)
    goal = line(args.goal)
    old = project_tasks.get(task)
    if old is not None and old["goal"] != goal:
        raise ValueError("Task already exists with different goal")
    if old is not None and old["status"] == "finished":
        focus.render(root, focus_states, records, project, out, usage(root, project, tasks))
        out("Task already finished: " + task)
        show_handoffs(unreceived_handoffs(
            root, (records.get(ident) for ident in old["handoffs"]), project, None, ()), out)
        return
    value = dict(old) if old else dict(
        schema_version=1, goal=goal, to=args.to, status="started", started_on=today.isoformat(),
        finished_on=None, checks=None, used=[], helped=[], not_helped=[], evidence=None,
        candidate=None, handoffs=[])
    if args.to is not None:
        value["to"] = args.to
    recipient = value["to"]
    elsewhere = received_handoffs(project_tasks) - set(value["handoffs"])
    handoffs = unreceived_handoffs(root, records.values(), project, recipient, elsewhere)
    if recipient is not None:
        value["handoffs"] = [*value["handoffs"], *(entry.id for entry in handoffs
                                                   if entry.id not in value["handoffs"])]
    if value != old:
        store(root, project, task, value, args.dry_run, out)
    focus.render(root, focus_states, records, project, out, usage(root, project, tasks))
    show_handoffs(handoffs, out)
    if handoffs and recipient is not None:
        out("Receipt at finish: --used ID only for handoffs actually used.")
    for entry in latest_handoffs(root, records.values(), project, recipient):
        if entry.id in elsewhere:
            out("受け取り済みの引き継ぎ：" + " ".join(entry.meta["title"].split()))
    out(("Preview: " if args.dry_run else "Task started: ") + task)


def finish(args, root, today, tasks, records, out):
    project, task = args.project, args.task
    old = tasks[project].get(task)
    if old is None:
        raise ValueError("Begin the task first")
    if len(args.candidate) > 1:
        raise ValueError("At most one candidate per task")
    candidate = args.candidate[0] if args.candidate else None
    if candidate:
        ids([candidate])
    used, helped, not_helped = map(ids, (args.used, args.helped, args.not_helped))
    # Showing a handoff at begin is not receiving its work. Only IDs explicitly
    # used at finish are receipts; keep them separate from lesson-use counts.
    handoffs = [ident for ident in used if ident in old["handoffs"] or
                (ident in records and isinstance(records[ident].meta.get("tags"), list)
                 and "handoff" in records[ident].meta["tags"])]
    used = [ident for ident in used if ident not in handoffs]
    if old["status"] == "finished":
        # Old vaults did not pass handoff IDs at finish. Preserve their recorded
        # receipts on an idempotent repeat; never replace a completed receipt.
        if handoffs and set(handoffs) != set(old["handoffs"]):
            raise ValueError("Completed task differs; cannot overwrite")
        handoffs = old["handoffs"]
    elif handoffs and (old["to"] is None or not all(
            handoff_valid(root, records.get(ident), project, old["to"]) for ident in handoffs)):
        raise ValueError("Used handoffs must be approved and addressed to the assigned agent in this project")
    if not set(helped + not_helped) <= set(used) or set(helped) & set(not_helped):
        raise ValueError("Helpful/not helpful must be distinct subsets of used IDs")
    evidence = line(args.evidence, bool(helped))
    value = dict(old, status="finished", finished_on=old["finished_on"] or today.isoformat(),
                 checks=line(args.checks), used=used, helped=helped, not_helped=not_helped,
                 evidence=evidence, candidate=candidate, handoffs=handoffs)
    if old["status"] == "finished":
        if value != old:
            raise ValueError("Completed task differs; cannot overwrite")
    else:
        if not all(used_record(root, records, ident, project) for ident in used):
            raise ValueError("Used IDs must identify approved knowledge in the project or common")
        if candidate:
            if not any(scoped_record(root, records, candidate, project, status)
                       for status in ("candidate", "active")):
                raise ValueError("Expected an in-scope candidate or already approved record")
        store(root, project, task, value, args.dry_run, out)
    out(("Preview: " if args.dry_run else "Task finished: ") + task)
    out("Candidate: " + candidate if candidate else "No candidate; nothing to add")
    finish_guidance(root, records, project, candidate, out)


def finish_guidance(root, records, project, candidate, out):
    """Suggest a next step, without recording a proposal or changing knowledge."""
    from . import proposal

    entry = records.get(candidate) if candidate else None
    unapproved = bool(candidate and scoped_record(root, records, candidate, project, "candidate"))
    scope = (entry.meta.get("project") or focus.COMMON) if unapproved else project
    # An outstanding local proposal takes priority; shared candidates may also
    # have a pending proposal in the common scope. Do not inspect other projects.
    for review_scope in dict.fromkeys((project, scope)):
        try:
            pending = [(ident, value) for ident, value in proposal.load(root, review_scope)
                       if value["decision"] == "pending"]
        except (OSError, ValueError, TypeError) as exc:
            out(f"Next: proposal status unavailable ({review_scope}); brain validate: {exc}")
            return
        if len(pending) > 1:
            out(f"Next: multiple pending proposals ({review_scope}); brain validate")
            return
        if pending:
            ident, value = pending[0]
            out(f"Next: human review pending proposal {ident} ({review_scope}, candidate {value['candidate']})")
            return
    if not candidate:
        out("Next: none; no proposal needed")
    elif scoped_record(root, records, candidate, project, "active"):
        out("Next: candidate already approved; no new proposal")
    elif not unapproved:
        out("Next: candidate unavailable; no new proposal")
    elif entry.meta["evidence"] == "hypothesis":
        out("Next: verify hypothesis before proposing; no new proposal")
    else:
        out(f"Next: review candidate {candidate}; brain slim --project {scope}")
        out(f"If useful, preview: brain slim --project {scope} --propose {candidate} --reason REASON (choose --remove OLD if full)")


def run(args, root, today, out):
    task_path(root, args.project, args.task)
    with transaction.locked(root, args.dry_run):
        tasks = load_tasks(root, args.project)
        entries, _ = load_all(root)
        records = focus.record_map(entries)
        if args.action == "begin":
            begin(args, root, today, tasks, records, out)
        else:
            finish(args, root, today, tasks, records, out)
