# AI Brain CLI 1.0 specification

[日本語](specification-1.0.ja.md) · How to use each command is in the [README](../README.md).

## Data format

A vault is a folder of UTF-8 files (`--root`, `BRAIN_ROOT`, or `./.brain`).

| Path | Contents |
|---|---|
| `inbox/ID.md` | Unapproved records (`status: candidate`) |
| `knowledge/CATEGORY/`, `lessons/OUTCOME/`, `prompts/`, `workflows/`, `decisions/` | Approved records (`status: active`) |
| `archive/ID.md` | Hand-moved `deprecated` records |
| `archive/records/ID.original` and `ID.json` | Archived original bytes; `schema_version`, `original`, `sha256`, `archived_on`, `reason` |
| `state/projects/PROJECT/focus.json` | `schema_version`, `focus`: list of `id`, `sha256` |
| `state/projects/PROJECT/tasks/TASK.json` | `schema_version`, `goal`, `to`, `status`, `started_on`, `finished_on`, `checks`, `used`, `helped`, `not_helped`, `evidence`, `candidate`, `handoffs` |
| `state/projects/PROJECT/proposals/ID.json` | `schema_version`, `candidate`, `candidate_hash`, `remove`, `reason`, `created`, `snapshot`, `decision`, `decided_on`, `selected` |
| `skills/NAME/SKILL.md`, `references.md` | Guide (kept if it exists) and generated list |
| `INDEX.md` | Generated list of approved records, updated in the same write as any command that changes which records are approved |
| `.brain-transaction.json`, `.brain-transaction.lock` | Present only during a write or after an interrupted one |

All `schema_version` values are `1`.

A record is Markdown with YAML front matter. The ID is `TYPE-YYYYMMDD-AGENT-6 characters`
and equals the file name.

- Required: `id`, `title`, `agent`, `type`, `category`, `status`, `evidence`, `created`,
  `updated`, `tags`, `sources`, `related`. A lesson also requires `outcome`
  (`success` or `failure`); other types have none. Optional: `project`
  (`null` means shared), `review_after`.
- `agent`: `claude-code`, `codex`, `dots`, `muse`
- `type`: `knowledge`, `lesson`, `prompt`, `workflow`, `decision`
- `category`: `ai`, `development`, `game`, `sns`, `marketing`, `monetization`
- `status`: `candidate`, `active`, `deprecated`
- `evidence`: `tested`, `sourced`, `observed`, `hypothesis`
- The body has these headings, all non-empty: `要点` (summary), `背景` (background),
  `根拠・検証結果` (evidence), `活用方法` (use), `注意点` (cautions).
- A handoff is a record tagged `handoff` and `to-AGENT`.

## Commands and aliases

`brain [--root PATH] COMMAND`. Exit code 0 is success, 1 is a refused or failed operation,
2 is a usage error. A reading command also exits with 1 when the vault folder does not exist:
`status`, `context`, `recall`, `network`, `validate`, `dedup`, and `slim` without `--apply`.

| Command | Saves |
|---|---|
| `status`, `context`, `recall` (alias `search`), `network`, `validate`, `dedup` | Never |
| `slim` (`--add`, `--remove`, `--archive`, `--propose`), `decide`, `restore` | Only with `--apply` |
| `init`, `handoff`, `mistake`, `remember` (alias `add`), `promote`, `loop begin`, `loop finish`, `index`, `skills sync`, `recover --rollback` | At once; `--dry-run` previews |

`brain COMMAND --help` lists the options.

## What stays the same in 1.x

- A newer 1.x opens vaults written by 0.4.1 or later, without a migration step.
  The reverse is not promised: use one version for everything that shares a vault.
- The commands, aliases and options of 1.0 are not removed and keep their meaning.
- Nothing is approved, pinned or archived without an explicit command. `slim`, `decide`
  and `restore` preview unless `--apply` is given.
- The CLI calls no model, sends nothing over the network and runs no background process.

Printed text is for people and agents to read. Its wording may change; do not parse it.

## Updating from 0.4.1 or later

1. Stop other agents that use the vault, and commit or copy the vault.
2. In the source checkout: `git fetch --tags`, `git checkout v1.1.0`, `python -m pip install .`
   in the same virtual environment as before. Do this wherever the vault is shared.
3. Run `brain --root PATH validate`. No files need converting. When coming from 1.0.0 or earlier,
   also run `brain --root PATH index` once, because `INDEX.md` may be out of date.
4. `init` never overwrites your files. Copy new guidance from the
   [packaged AGENTS.md](../scripts/brain/defaults/AGENTS.md) into your instructions, and
   add `.brain-transaction.json` and `.brain-transaction.lock` to the vault's `.gitignore`
   if they are missing. To have agents open `INDEX.md` before work in every project, paste
   [this instruction](../README.md#have-agents-read-it-before-work) once.

Differences you may notice:

- From 1.0.0 to 1.1.0: `promote`, `slim --archive`, `restore` and an accepted `decide` update
  `INDEX.md` together with the records, and create it if it is missing. Before, it stayed
  old until `brain index`. After hand edits, `brain index` is still needed.
- From 1.0.0 to 1.1.0: reading commands exit with 1 and name the folder when the vault does not
  exist. Before, some of them (`status`, `context`, `recall`, `validate`, `dedup` and the `slim`
  list) answered as if it were empty, with exit code 0. An existing empty folder still
  works, and commands that save still create the folder.
- From 0.6 to 0.8: showing a handoff in a task no longer counts as receiving it. Name the
  ones you actually used with `loop finish --used ID`, including in tasks begun before
  updating. Receipts of finished tasks are kept.
- A lesson saved earlier with `project: common` cannot be used as a shared lesson. If a proposal
  for it is still pending, first close it after updating with
  `decide PROPOSAL_ID --project common --reject --apply` (`status --project common --learning`
  shows the ID). This leaves the file in `inbox/`; rejecting it with 0.8 would archive it.
  After the change below, propose it again with
  `slim --project common --propose ID --reason REASON --apply`. Change that
  line to `project: null` in the file. If it was already selected, it then shows as
  `要再承認`; select it again with `slim --project common --add ID --remove ID --apply`.

0.4.1, 0.6.0, 0.7.0, 0.8.0 and the untagged 0.5.0 are covered by
[synthetic vaults made with each version](../tests/test_upgrade.py).

## Recovery

- Interrupted write or leftover lock: follow
  [Recover interrupted file changes](../README.md#recover-interrupted-file-changes).
- Archived by mistake: [Archive and restore](../README.md#archive-and-restore).
- `validate` reports a broken file: it names the file. Restore that file from your copy or
  Git history, then validate again. The CLI does not repair hand edits.

## The six rules and where they are checked

Each test runs the command line entry point.

| Rule | What the CLI does | Tests |
|---|---|---|
| 1. At most 7 | Refuses an eighth, counting shared and project lessons once | `test_slim`: `test_combined_cap_and_atomic_swap_preserve_original`, `test_common_update_checks_all_projects_and_deduplicates` |
| 2. Machine-enforceable things are tests or settings | The CLI cannot judge this; a person does. Once a lesson became a test, `slim --archive ID --reason "now a test" --apply` removes it from every list | `test_archive`: `test_roundtrip_excludes_all_views_and_preserves_raw_bytes` |
| 3. One in, one out; no forced filling | `--add NEW --remove OLD` swaps at once; an empty list is valid | `test_slim`: `test_combined_cap_and_atomic_swap_preserve_original`, `test_empty_vault_and_existing_status_are_read_only` |
| 4. Review after every task, unused first | `loop finish` records use and names the next step; lists show the counts. Choosing what to drop is a person's decision | `test_loop`: `test_usage_and_outcomes_are_real_and_idempotent`, `test_finish_guides_new_candidate_without_creating_proposal` |
| 5. Same page, one item one line | `slim`, `loop begin` and `status --learning` print the same rows | `test_loop`: `test_shared_page_reads_the_same_before_and_inside_a_task` |
| 6. One reasoned proposal, a human decides | One pending proposal per project; `decide` needs `--apply`; no candidate, no proposal | `test_decide`: `test_pending_max_one_and_changed_candidate`, `test_empty_slot_and_readonly_preview`; `test_loop`: `test_finish_without_candidate_needs_no_further_selection` |

The approval step is a working convention, not access control.
