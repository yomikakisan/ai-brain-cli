"""Project-scoped handoffs and lessons with a human review step."""
from datetime import datetime, timezone
from . import checks, commands, schema, gitinfo, focus
from .entry import sections

COMMANDS = ("handoff", "mistake", "context", "status")


def register(sub):
    for name in COMMANDS:
        parser = sub.add_parser(name)
        parser.add_argument("--project", required=True)
        if name in ("context", "status"):
            parser.add_argument("--to", choices=schema.AGENTS)
            parser.add_argument("--limit", type=int, default=5)
            if name == "context":
                parser.add_argument("--chars", type=int, default=3000)
            else:
                parser.add_argument("--learning", action="store_true", help="Show selected lessons, pending proposals, unfinished tasks and one-line handoffs")
            continue
        parser.add_argument("--agent", required=True, choices=schema.AGENTS)
        parser.add_argument("--title", required=True)
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--evidence", choices=["observed", "tested", "hypothesis"],
                            default="observed")
        if name == "handoff":
            parser.add_argument("--to", required=True, choices=schema.AGENTS)
            parser.add_argument("--no-git", action="store_true")
            parser.add_argument("--done", required=True)
            parser.add_argument("--next", required=True)
            parser.add_argument("--blocked")
            parser.add_argument("--checks", required=True)
        else:
            for key in ("symptom", "cause", "fix", "prevent", "checks"):
                parser.add_argument("--" + key, required=True)


def record(args, root, today, out):
    handoff = args.cmd == "handoff"
    tags = ["handoff", "to-" + args.to] if handoff else ["mistake"]
    tags.append("utc-" + datetime.now(timezone.utc).isoformat())
    meta = dict(title=args.title, project=args.project, agent=args.agent,
                type="workflow" if handoff else "lesson", category="development",
                evidence=args.evidence, tags=tags, sources=[], related=[])
    if handoff:
        if not args.no_git:
            tags.extend(gitinfo.snapshot(root))
        fields = [args.done, f"{args.agent} -> {args.to}", args.checks,
                  args.next, args.blocked or "No blocker reported"]
    else:
        meta["outcome"] = "failure"
        fields = [args.symptom, args.cause, args.checks, args.fix, args.prevent]
    if any(not x.strip() or len(x.splitlines()) != 1 for x in [args.title, *fields]):
        raise commands.BrainError("Use non-empty single-line values")
    body = f"# {args.title}\n" + "".join(
        f"\n## {heading}\n{value}\n" for heading, value in zip(schema.SECTIONS, fields))
    commands.add_record(root, meta, body, today, args.dry_run, out)


def handoff_route(entry):
    """Canonical sender/recipient route for an actionable handoff."""
    recipients = tuple(sorted(agent for agent in schema.AGENTS
                              if "to-" + agent in entry.meta["tags"]))
    if len(recipients) != 1:
        return None
    return (entry.meta["project"], entry.meta["agent"], recipients[0])


def recorded_order(entry):
    # Promotion changes updated, not the time the handoff was recorded.
    timestamp = next((tag for tag in entry.meta["tags"] if tag.startswith("utc-")), "")
    return (str(entry.meta["created"]), timestamp, entry.id)


def run(args, root, today, out):
    if not schema.PROJECT_RE.fullmatch(args.project):
        raise commands.BrainError("Invalid project slug")
    if args.cmd in ("handoff", "mistake"):
        return record(args, root, today, out)
    if args.limit < 1 or getattr(args, "chars", 1) < 1:
        raise commands.BrainError("Expected a positive limit")
    learning = args.cmd == "status" and args.learning
    if learning:
        from . import loop
        focus.show(root, args.project, out)
        loop.show_open_tasks(root, args.project, args.limit, out)
        out("Handoffs:")
    rows = []
    for status in (["candidate", "active"] if args.cmd == "status" else ["active"]):
        hits = commands.search(root, [], status=status, project=args.project, limit=None)
        hits = [item for item in hits if not checks.validate_entry(item)]
        hits.sort(key=lambda entry: (str(entry.meta.get("updated")), next((tag for tag in entry.meta.get("tags", []) if tag.startswith("utc-")), "")), reverse=True)
        latest = {}
        if args.cmd == "context":
            for item in hits:
                if "handoff" not in item.meta["tags"]:
                    continue
                route = handoff_route(item)
                if route is not None and (route not in latest
                        or recorded_order(item) > recorded_order(latest[route])):
                    latest[route] = item
            # Stable sort preserves newest-first order within each priority.
            # Actionable handoffs and local lessons must not be crowded out
            # by newer, project-neutral knowledge when the limit is applied.
            hits.sort(key=lambda item: (
                0 if "handoff" in item.meta["tags"] else
                1 if item.meta.get("project") == args.project else 2))
        for item in hits:
            tags = item.meta["tags"]
            handoff = "handoff" in tags
            if handoff and args.to and "to-" + args.to not in tags:
                continue
            if handoff and args.cmd == "context" and latest.get(handoff_route(item)) is not item:
                continue
            if args.cmd == "status" and not handoff:
                continue
            kind = "handoff" if handoff else item.meta.get("outcome") or item.meta["type"]
            header = (f"[{status} / {kind} / {item.meta['evidence']}] {item.meta['title']} "
                      f"({item.id})")
            if handoff:
                header += gitinfo.display(tags)
            if learning:
                route = handoff_route(item)
                header += f" | {route[1]} → {route[2]}" if route else " | route unavailable"
                rows.append(" ".join(header.split()))
                continue
            values = sections(item.body)
            if handoff:
                labels = ["Done", "Route", "Checks", "Next", "Blockers"]
            elif kind == "failure":
                labels = ["Symptom", "Cause", "Checks", "Fix", "Prevention"]
            else:
                labels = ["Summary", "Background", "Evidence", "Usage", "Notes"]
            rows.append(header + "\n" + "\n".join(
                f"{label}: {values[key].strip()}" for label, key in zip(labels, schema.SECTIONS)))
    result = ("\n" if learning else "\n\n").join(rows[:args.limit]) or "No matching records."
    budget = getattr(args, "chars", len(result))
    out(result if len(result) <= budget else result[:budget-1] + "…")
