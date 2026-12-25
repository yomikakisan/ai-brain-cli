"""Read only the explicitly recorded, one-hop links between approved lessons."""
from . import focus, schema, transaction
from .entry import ParseError, entry_paths, load

LIMIT = 5


def register(sub):
    parser = sub.add_parser("network", help="Show up to five direct related knowledge records")
    parser.add_argument("id", metavar="ID")
    parser.add_argument("--project", required=True)
    parser.add_argument("--limit", type=int, default=LIMIT, help="1-5 direct links (default: 5)")


def approved_records(root, project):
    # Use the existing vault and eligibility rules, checking paths *before*
    # reading them. Missing, malformed and unsafe files are not usable links.
    entries = []
    for path in entry_paths(root):
        try:
            safe = transaction._safe(root, path.relative_to(root).as_posix())
            entries.append(load(safe, root))
        except (OSError, ValueError, ParseError):
            continue
    records = {}
    for ident, entry in focus.record_map(entries).items():
        try:
            if schema.ID_RE.fullmatch(ident) and focus.eligible(root, entry, project):
                records[ident] = entry
        except (OSError, ValueError, TypeError):
            # A malformed entry must not prevent discovery of the other links.
            continue
    return records


def title(entry):
    return " ".join(entry.meta["title"].split())


def run(args, root, out):
    project = focus.project_slug(args.project)
    if not schema.ID_RE.fullmatch(args.id):
        raise ValueError("Invalid entry ID")
    if not 1 <= args.limit <= LIMIT:
        raise ValueError(f"Expected --limit between 1 and {LIMIT}")
    records = approved_records(root, project)
    target = records.get(args.id)
    if target is None:
        raise ValueError("参照不可: 対象はこのプロジェクトの承認済み知見ではありません")

    # The outgoing order is the user's existing related list. Incoming-only
    # links use a stable ID order. A two-way link still occupies one row.
    outgoing = list(dict.fromkeys(ident for ident in target.meta["related"]
                                  if ident != target.id and schema.ID_RE.fullmatch(ident)))
    incoming = {ident for ident, entry in records.items()
                if ident != target.id and target.id in entry.meta["related"]}
    valid_out = [ident for ident in outgoing if ident in records]
    unavailable = [ident for ident in outgoing if ident not in records]
    ordered = (valid_out + sorted(incoming - set(outgoing)) + unavailable)
    out(f"Network | {project} | {target.id} | {title(target)} | {target.meta['evidence']}")
    if not ordered:
        out("関連知見なし")
        return
    out(f"関連知見: {len(ordered)} (表示 {min(args.limit, len(ordered))}/{len(ordered)})")
    for ident in ordered[:args.limit]:
        entry = records.get(ident)
        if entry is None:
            # Only an ID already present in the visible target's related list
            # may be shown. Never reveal metadata of an inaccessible record.
            out(f"→ {ident} | 参照不可")
            continue
        direction = "↔" if ident in incoming and ident in outgoing else "←" if ident in incoming else "→"
        scope = entry.meta.get("project") or focus.COMMON
        out(f"{direction} {ident} | {title(entry)} | {scope} | {entry.meta['evidence']}")
