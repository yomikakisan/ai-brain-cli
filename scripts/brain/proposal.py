"""One explicit AI proposal, followed by a separate human decision."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date

from . import archive, checks, focus, schema, skills, transaction
from .entry import load_all

ID = re.compile(r"[a-f0-9]{32}")


def path_for(root, project, ident):
    if not isinstance(ident,str) or not ID.fullmatch(ident):
        raise ValueError("Invalid proposal ID")
    return transaction._safe(root, f"state/projects/{focus.project_slug(project)}/proposals/{ident}.json")


def read(root, project, ident):
    path = path_for(root, project, ident)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        fields = {"schema_version","candidate","candidate_hash","remove","reason","created",
                  "snapshot","decision","decided_on","selected"}
        if (not isinstance(data,dict) or set(data) != fields or type(data["schema_version"]) is not int
                or data["schema_version"] != 1 or not isinstance(data["candidate"],str)
                or not schema.ID_RE.fullmatch(data["candidate"])
                or not isinstance(data["candidate_hash"],str)
                or not re.fullmatch("[a-f0-9]{64}",data["candidate_hash"])
                or data["decision"] not in ("pending","accepted","rejected")
                or not isinstance(data["snapshot"],str) or not re.fullmatch("[a-f0-9]{64}",data["snapshot"])):
            raise ValueError("Invalid proposal")
        for key in ("remove","selected"):
            if data[key] is not None and (not isinstance(data[key],str) or not schema.ID_RE.fullmatch(data[key])):
                raise ValueError("Invalid proposal entry ID")
        archive.reason_line(data["reason"])
        for key in ("created","decided_on"):
            if key == "decided_on" and data["decision"] == "pending":
                if data[key] is not None or data["selected"] is not None:
                    raise ValueError("Invalid pending proposal")
            elif not isinstance(data[key],str):
                raise ValueError("Invalid proposal date")
            else:
                date.fromisoformat(data[key])
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{path.relative_to(root).as_posix()}: {exc}") from exc
    return data


def load(root, project):
    base = root/"state"/"projects"/focus.project_slug(project)/"proposals"
    for part in (base.parent.parent.parent,base.parent.parent,base.parent,base):
        if part.is_symlink() or (part.exists() and not part.is_dir()):
            raise ValueError(f"Unsafe proposal folder: {part.relative_to(root)}")
    return [(p.stem,read(root,project,p.stem)) for p in sorted(base.glob("*.json"))]


def exchange(p, records):
    """Say what goes out and what comes in, by content instead of by ID."""
    def readable(ident, text):
        entry = records.get(ident)
        return text(entry) if entry and not checks.validate_entry(entry) else ident
    added = readable(p["candidate"], lambda entry: f"「{focus.headline(entry)}」（{focus.evidence(entry)}）")
    if not p["remove"]:
        return f"{added}を入れる（空き枠）"
    removed = readable(p["remove"], lambda entry: f"「{focus.one_line(entry.meta['title'])}」")
    return f"{removed}を外し、{added}を入れる"


def show(root, project, records, out):
    try:
        pending = [(ident,p) for ident,p in load(root,project) if p["decision"] == "pending"]
        out(f"提案: {len(pending)}")
        for ident,p in pending:
            out(f"- {exchange(p,records)} | 理由: {p['reason']} | {ident}")
        if len(pending) > 1:
            out("複数の未決提案があります。brain validateで確認してください")
    except (ValueError,OSError,TypeError) as exc:
        out(f"提案を表示できません: {exc}")


def validate(root):
    base = root/"state"/"projects"
    if not base.exists() or base.is_symlink():
        return []
    errors = []
    for path in sorted(base.iterdir()):
        if not (path/"proposals").exists() and not (path/"proposals").is_symlink():
            continue
        try:
            pending = [i for i,p in load(root,path.name) if p["decision"] == "pending"]
            if len(pending)>1:
                errors.append(f"{path.name}: multiple pending proposals")
        except (ValueError,OSError,TypeError) as exc:
            errors.append(f"{path.name}: {exc}")
    return errors


def candidate(root, records, ident, project):
    entry = records.get(ident)
    if (entry is None or checks.validate_entry(entry) or entry.meta["status"] != "candidate"
            or entry.meta["evidence"] == "hypothesis" or "handoff" in entry.meta["tags"]
            or entry.meta.get("project") != (None if project == focus.COMMON else project)
            or not transaction._safe(root,entry.rel).is_file()
            or ident in archive.reserved_ids(root)):
        raise ValueError("Expected an in-scope unapproved non-hypothetical knowledge record")
    return entry


def fingerprint(root, states, records, project):
    """Remember the selected IDs, slot hashes and actual reviewed source bytes."""
    scopes = sorted(states) if project == focus.COMMON else [focus.COMMON,project]
    data = {}
    for scope in scopes:
        data[scope]=[]
        for row in states.get(scope,[]):
            entry=records.get(row["id"])
            actual = focus.digest(entry) if focus.eligible(root,entry,scope) else None
            data[scope].append([row["id"],row["sha256"],actual])
    return hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()


def selected_states(states,project,ident,hash_value,remove,retire_globally=False):
    rows = list(states.get(project,[]))
    if remove:
        if remove not in {r["id"] for r in rows}:
            raise ValueError("Choose one locally selected ID; inherited common requires its own proposal")
        rows = [row for row in rows if row["id"] != remove]
    result = dict(states)
    result[project] = rows
    if ident in {row["id"] for _,row in focus.combined(result,project)}:
        raise ValueError("Already selected")
    rows.append({"id":ident,"sha256":hash_value})
    effective = ({scope: [row for row in rows if row["id"] != remove]
                  for scope, rows in result.items()} if retire_globally else result)
    if focus.overflows(effective):
        raise ValueError("Use one in, one out; focus limit exceeded")
    return result


def may_archive(root,records,project,ident):
    entry = records.get(ident)
    return bool(ident and focus.eligible(root,entry,project)
                and (entry.meta.get("project") or focus.COMMON)==project)


def propose(args,root,today,out):
    project=focus.project_slug(args.project)
    if args.add or args.archive or not args.reason:
        raise ValueError("--propose requires --reason, optional --remove, no --add/--archive")
    with transaction.locked(root,not args.apply):
        if any(p["decision"]=="pending" for _,p in load(root,project)):
            raise ValueError("Resolve the pending proposal before creating another")
        entries,_=load_all(root)
        records=focus.record_map(entries)
        entry=candidate(root,records,args.propose,project)
        states=focus.load_states(root)
        selected_states(states,project,entry.id,focus.digest(entry),args.remove,
                        may_archive(root,records,project,args.remove))
        ident=uuid.uuid4().hex
        data={"schema_version":1,"candidate":entry.id,"candidate_hash":focus.digest(entry),
              "remove":args.remove,"reason":archive.reason_line(args.reason),"created":today.isoformat(),
              "snapshot":fingerprint(root,states,records,project),"decision":"pending",
              "decided_on":None,"selected":None}
        focus.render(root,states,records,project,out)
        out(f"New: {entry.id} | {focus.display_summary(entry)}")
        out(f"Proposal ID: {ident}")
        out(f"提案 | {exchange(data,records)} | 理由: {data['reason']}")
        transaction.apply(root,{path_for(root,project,ident):archive.json_bytes(data)},not args.apply,out)
        out("Proposal recorded (no knowledge changed)" if args.apply else "Preview only; use --apply to record proposal")


def register(sub):
    parser=sub.add_parser("decide",help="Review a recorded proposal; explicit human decision")
    parser.add_argument("id")
    parser.add_argument("--project",required=True)
    decision=parser.add_mutually_exclusive_group(required=True)
    decision.add_argument("--accept",action="store_true")
    decision.add_argument("--remove",metavar="ID",help="Accept, but choose a different removal")
    decision.add_argument("--reject",action="store_true")
    apply=parser.add_mutually_exclusive_group()
    apply.add_argument("--apply",action="store_true")
    apply.add_argument("--dry-run",action="store_true")


def decide(args,root,today,out):
    from . import commands
    project=focus.project_slug(args.project)
    if args.remove is not None and not schema.ID_RE.fullmatch(args.remove):
        raise ValueError("Invalid removal entry ID")
    with transaction.locked(root,not args.apply):
        p=read(root,project,args.id)
        if p["decision"]!="pending":
            raise ValueError("Proposal already decided")
        records=focus.record_map(load_all(root)[0])
        states=focus.load_states(root)
        changes={}
        old=args.remove if args.remove is not None else p["remove"]
        if not args.apply:
            focus.render(root,states,records,project,out)
        out(f"Proposal: {args.id} | {exchange(dict(p,remove=args.remove or p['remove']),records)} | 理由: {p['reason']}")
        if args.reject:
            # Stale proposals can always be closed without altering changed originals.
            entry=records.get(p["candidate"])
            try:
                entry=candidate(root,records,p["candidate"],project)
                unchanged=(focus.digest(entry)==p["candidate_hash"]
                           and fingerprint(root,states,records,project)==p["snapshot"])
            except (ValueError,OSError):
                unchanged=False
            if unchanged:
                changes,_=archive.archive_changes(root,entry,states,today,"Rejected proposal: "+args.id)
            else:
                out("Candidate or focus changed or missing; close proposal without modifying candidate")
            p.update(decision="rejected",decided_on=today.isoformat(),selected=None)
        else:
            entry=candidate(root,records,p["candidate"],project)
            if (focus.digest(entry)!=p["candidate_hash"]
                    or fingerprint(root,states,records,project)!=p["snapshot"]):
                raise ValueError("Stale proposal; reject and create a new one")
            promoted,promotion=commands.plan_promotion(root,entry.id,today)
            raw=promotion[promoted.path]
            out(f"New: {entry.id} | {focus.display_summary(entry)}")
            target=selected_states(states,project,entry.id,hashlib.sha256(raw).hexdigest(),old,
                                   may_archive(root,records,project,old))
            changes.update(promotion)
            archived=set()
            if old:
                retiring=records.get(old)
                # Common source selected by one project may be unpinned, not globally forgotten.
                if may_archive(root,records,project,old):
                    retiring_changes,affected=archive.archive_changes(root,retiring,target,today,"Replaced by proposal: "+args.id)
                    changes.update(retiring_changes)
                    archived.add(old)
                    if any(t.startswith("skill=") for t in retiring.meta["tags"]):
                        changes.update({path:content.encode("utf-8") for path,content in
                                        skills.plan(root,exclude={old}).items()})
                    out("Archive removed record: "+old+" | affected focus: "+(", ".join(affected) or project))
                else:
                    out("Unpin only (source retained or unavailable): "+old)
            changes.update(commands.index_change(root,promoted,archived))
            changes[focus.path_for(root,project)]=archive.json_bytes({"schema_version":1,"focus":target[project]})
            out(f"Accept: {entry.id} | remove: {old or 'none'}")
            p.update(decision="accepted",decided_on=today.isoformat(),selected=old)
        changes[path_for(root,project,args.id)]=archive.json_bytes(p)
        transaction.apply(root,changes,not args.apply,out)
        out("Decision applied" if args.apply else "Preview only; a human must review and use --apply")
        if args.apply:
            # Show the list as it is now, not the one the decision replaced.
            focus.render(root,focus.load_states(root,project),focus.record_map(load_all(root)[0]),project,out)
