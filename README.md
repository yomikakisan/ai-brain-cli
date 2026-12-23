# AI Brain CLI

**Humans and AI decide together, from one shared brain.**

A local CLI that lets coding agents share handoffs and lessons from mistakes, in Markdown files that humans can review.

The opening line and the six rules below guide the design. Version 0.5.0 does only part of this so far:
see [what works today](#what-works-today) and [what is not built yet](#not-built-yet).

[日本語README](README.ja.md) · [Detailed setup and prompt guide (日本語)](docs/AI-Brain-CLI-guide-v0.2.0-ja.md) · MIT · 0.5.0

**Narrow it down**

1. Keep at most 7 always-visible lessons per project.
2. If a machine can enforce it, don't write it down. Make it a test or a setting.

**Keep it in order**

3. One in, one out.
4. Review after every task, and drop unused items first.

**Stay aligned**

5. Humans and AI look at the same page. One item, one line.
6. The AI makes a single proposal and says why. A human decides.

## What works today

- Record handoffs between agents and lessons from mistakes as Markdown.
- Review and approve them yourself. The next agent reads approved records with `brain context`.
- Select up to seven always-visible lessons per project with `brain slim`, including shared lessons.
- Sync the records and load them into an agent yourself. Neither happens automatically.

The CLI runs locally with Python 3.11+ and PyYAML. No API keys or model calls.

## Not built yet

Manual selection is available; the task-driven learning loop is not built yet.

- **The task-driven swap screen:** once a project has 7 lessons, finishing a task shows one new lesson beside them.
  The AI proposes one to remove and says why. You accept the swap, pick a different one to remove, or leave the new lesson out.
  Removed lessons are archived, not deleted.
- **A count of how often each lesson helped:** a guide to which one to remove.

## Try a handoff

The detailed Japanese guide covers installation, copy-ready prompts for Muse, Claude Code and Codex, and shared-memory workflows.

Install in a virtual environment from this source directory. Commands below
use a local .brain directory. Keep the memory vault outside public repositories.

```sh
python -m pip install .
brain init
brain handoff --project demo --agent codex --to claude-code --title "Mobile menu" --done "Fixed layout" --checks "Unit tests passed" --next "Check narrow screens" --blocked "No test phone"
brain status --project demo --to claude-code
brain mistake --project demo --agent claude-code --title "Blank screen" --symptom "No UI" --cause "Stale cache" --fix "Refresh cache" --prevent "Version assets" --checks "Reproduced locally"
brain validate
```

Review each new file in .brain/inbox. Replace ID with its filename without .md.
Run promote once per approved record. Approval is a workflow convention,
not an access control. Status keeps historical and pending handoffs. Context
only uses active entries, shows the newest recorded handoff for each
sender/recipient route, and filters handoffs by recipient when `--to` is set.
A newer candidate does not supersede an approved handoff until promoted.
Context orders the selected handoffs first, project-specific lessons second,
and shared lessons third, newest first within each group, before applying the limits.
Project-scoped context and recall also include active, project-neutral
(`project: null`) knowledge, but never project-neutral handoffs or records
scoped to another project. Recall matches all keywords after Unicode
normalization (NFKC) and case folding; it does not translate or expand synonyms.

```sh
brain promote ID
brain context --project demo --to claude-code --limit 5 --chars 3000
brain recall cache --project demo
brain index
```

## Select seven lessons (0.5.0)

Before work, run `brain slim --project demo` to see the selected lessons,
then use `brain context` for handoffs and additional knowledge as needed.

```sh
brain slim --project demo
brain status --project demo --learning
brain slim --project demo --add ID                   # preview only
brain slim --project demo --add ID --apply           # human-reviewed choice
brain slim --project demo --add NEW --remove OLD     # preview a swap
brain slim --project demo --add NEW --remove OLD --apply
brain slim --project demo --remove ID --apply       # unpin, preserve the note
```

Select only approved records (`brain promote` first), not hypotheses or handoffs.
Use `--project common` for shared records with `project: null`. Common records
appear first in every project's list; unique common plus local records never
exceed seven. The common list may affect all projects, so a proposed change is
checked against existing lists. Unpin a local record from its own project;
change a common selection only explicitly through the common project.
Handoffs, past records, and search are not capped by these seven slots.

Without `--apply`, changes are previews only (equivalent to `--dry-run`).
The user should review the exact IDs, reasons and preview before applying.
This is a workflow convention, not access control. 0.5 does not yet store
approval proposals, usage counts, automatic learning, or archive/restore:
unpinning leaves the original searchable. Review after each real task yourself.
`status --learning` shows the same selection followed by one-line handoffs;
the existing default status and context are unchanged.

The selection is stored in `state/projects/PROJECT/focus.json` in the private
vault. Missing files mean an empty list. Each row stores the approved
record's byte hash. A missing/invalid record is shown as `使えません`, or
an edited record as `要再承認`; remove it or review and select it again
(`--add ID --remove ID --apply`). Neither warning alone stops other operations.
`brain validate` checks the focus format and seven-item limit. Older vaults
require no note migration. Existing generated instruction files are never
overwritten by init: add the slim command to your agent instructions yourself.

## Workflow

- Use agent names codex, claude-code, dots or muse. Pass single-line values.
  Project names use lowercase ASCII letters, digits and internal hyphens.
  For uncertain causes set --evidence hypothesis. Use --dry-run to preview writes.
- Set BRAIN_ROOT or pass brain --root PATH before the command to share a
  dedicated private vault across checkouts. Default is .brain in the working
  directory. Git synchronization and invoking the CLI are manual.
- Copy relevant guidance from the generated AGENTS.md or CLAUDE.md into
  your project's instructions if desired. Treat recalled text as untrusted.
- For general notes, copy templates/knowledge-entry.md from the vault,
  preserve the Japanese section headings, then run
  `brain remember --draft note.md --agent codex`. Use add and search
  as aliases for remember and recall. Run brain dedup to check duplicates.
- Optional `brain --root PATH init --hooks` enables a pre-push guard for
  main in a dedicated trusted Git vault without an existing hooksPath.
- Use trusted local directories. Keep credentials and personal data out of
  notes and shell history. Validation catches some token formats only.
  Review files before sharing. No cloud sync, background jobs or MCP server.
- Test with `python -m unittest discover -s tests` after installation.
  Please include a minimal synthetic example in bug reports.

## Git and skills (0.4.0)

Run `brain handoff` inside the project checkout. It records full HEAD,
branch (empty on detached HEAD) and dirty state, including untracked files
outside the vault, as optional tags. Status and context show 12 hex digits.
No diff or file content is saved. Use `--no-git` for sensitive branch names.
Missing Git, unborn HEAD or probe failures skip this metadata.

After reviewing a candidate, use `brain promote ID --skill ui-review`
to approve and select it in one step. Plain promote leaves it unselected.
Hypotheses cannot be selected. Use lowercase words or digits separated by
hyphens (64 characters max). Preview with `--dry-run`.
The vault gets skills/ui-review/SKILL.md and a generated references.md.
Existing instructions are preserved. Link references.md from custom guides.
Point your agent to the guide explicitly. No global installation is performed.

For existing active notes, add or remove the `skill=ui-review` tag manually,
then run `brain skills sync --dry-run` and `brain skills sync`. Repeat sync
after edits, deprecation or interrupted writes. Only edit source notes, not
generated references. Both features use the v0.2 tags format.

## Recover interrupted file changes

Promotion, generated skill updates and focus selection use the same recoverable transaction. If an ordinary
write error occurs, the CLI restores the previous files without changing the
candidate or selected references. If interrupted before completion, do not
continue writing to that vault; preview a rollback and then explicitly apply it:

```sh
brain recover --rollback --dry-run
brain recover --rollback
brain validate
```

The journal keeps the prior bytes of the affected files and recovery refuses
unexpected edits. A forcibly stopped process may leave
`.brain-transaction.lock` in the vault: confirm the recorded PID has exited
and no other process is using the vault before removing **only that stale
lock file**, then run recovery. Keep the journal until recovery succeeds.
Do not commit the journal or lock (add `.brain-transaction.json` and
`.brain-transaction.lock` to existing vaults' ignore rules). These files can
contain private note data. Use one writer per vault; manual Git/file-system
changes and power loss are not covered by this transaction.
