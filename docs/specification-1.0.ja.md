# AI Brain CLI 1.0 の仕様

[English](specification-1.0.md) · 各コマンドの使い方は [README](../README.ja.md) にあります。

## データ形式

保存庫はUTF-8のファイルを置くフォルダです（`--root`、`BRAIN_ROOT`、または `./.brain`）。

| 場所 | 内容 |
|---|---|
| `inbox/ID.md` | 未承認の記録（`status: candidate`） |
| `knowledge/分類/`、`lessons/結果/`、`prompts/`、`workflows/`、`decisions/` | 承認済みの記録（`status: active`） |
| `archive/ID.md` | 手で移した `deprecated` の記録 |
| `archive/records/ID.original` と `ID.json` | 保管した原本のバイト列と、`schema_version`、`original`、`sha256`、`archived_on`、`reason` |
| `state/projects/作品/focus.json` | `schema_version`、`focus`（`id` と `sha256` のリスト） |
| `state/projects/作品/tasks/作業.json` | `schema_version`、`goal`、`to`、`status`、`started_on`、`finished_on`、`checks`、`used`、`helped`、`not_helped`、`evidence`、`candidate`、`handoffs` |
| `state/projects/作品/proposals/ID.json` | `schema_version`、`candidate`、`candidate_hash`、`remove`、`reason`、`created`、`snapshot`、`decision`、`decided_on`、`selected` |
| `skills/名前/SKILL.md`、`references.md` | 手順書（あれば保持）と、生成される一覧 |
| `INDEX.md` | 生成される承認済み記録の一覧。承認済みの記録が変わるコマンドが、同じ書き込みの中で更新する |
| `.brain-transaction.json`、`.brain-transaction.lock` | 書き込み中と、中断したあとだけ存在する |

`schema_version` はすべて `1` です。

記録はYAML Front Matter付きのMarkdownです。IDは `種類-YYYYMMDD-agent-6文字` で、ファイル名と同じです。

- 必須: `id`、`title`、`agent`、`type`、`category`、`status`、`evidence`、`created`、`updated`、
  `tags`、`sources`、`related`。lessonは `outcome`（`success` か `failure`）も必須で、ほかの種類には書きません。
  任意: `project`（`null` は共通）、`review_after`。
- `agent`: `claude-code`、`codex`、`dots`、`muse`
- `type`: `knowledge`、`lesson`、`prompt`、`workflow`、`decision`
- `category`: `ai`、`development`、`game`、`sns`、`marketing`、`monetization`
- `status`: `candidate`、`active`、`deprecated`
- `evidence`: `tested`、`sourced`、`observed`、`hypothesis`
- 本文には `要点`、`背景`、`根拠・検証結果`、`活用方法`、`注意点` の見出しがすべて必要で、空にできません。
- 引き継ぎは `handoff` と `to-agent名` のタグを持つ記録です。

## 公開コマンドと別名

`brain [--root PATH] コマンド` の形です。終了コードは 0 が成功、1 が拒否または失敗、2 が指定の誤りです。
読み取りのコマンド（`status`、`context`、`recall`、`network`、`validate`、`dedup`、`--apply` のない `slim`）は、
保存庫のフォルダがないときも 1 で終わります。

| コマンド | 保存するとき |
|---|---|
| `status`、`context`、`recall`（別名 `search`）、`network`、`validate`、`dedup` | 保存しない |
| `slim`（`--add`、`--remove`、`--archive`、`--propose`）、`decide`、`restore` | `--apply` を付けたときだけ |
| `init`、`handoff`、`mistake`、`remember`（別名 `add`）、`promote`、`loop begin`、`loop finish`、`index`、`skills sync`、`recover --rollback` | すぐ保存。`--dry-run` で予定を確認 |

指定できる項目は `brain コマンド --help` で確認します。

## 1.x で変えない約束

- 新しい1.xは、0.4.1以降で書いた保存庫を移行の作業なしで開けます。
  逆向き（古い版で新しい保存庫を開く）は約束しません。保存庫を共有する場所は同じ版にそろえてください。
- 1.0のコマンド、別名、指定項目は削除せず、意味も変えません。
- 明示的なコマンドなしに、承認・常時参照への登録・保管はしません。
  `slim`、`decide`、`restore` は `--apply` がなければプレビューです。
- CLIはAIモデルを呼ばず、ネットワークへ送信せず、常駐処理を持ちません。

画面の出力は人とAIが読むためのものです。文言は変わることがあるので、プログラムで解析しないでください。

## 0.4.1以降からの更新

1. 保存庫を使うほかのAIを止め、保存庫をコミットするか複製します。
2. ソースの作業フォルダで `git fetch --tags`、`git checkout v1.1.0` のあと、これまでと同じ仮想環境で
   `python -m pip install .` を実行します。保存庫を共有するすべての場所で行います。
3. `brain --root PATH validate` を実行します。ファイルの変換は不要です。1.0.0以前からの更新では、
   `INDEX.md` が古いことがあるので、`brain --root PATH index` も1回実行します。
4. `init` は既存のファイルを上書きしません。
   [同梱の AGENTS.md](../scripts/brain/defaults/AGENTS.md) の新しい案内を自分の指示文に追記し、
   保存庫の `.gitignore` に `.brain-transaction.json` と `.brain-transaction.lock` がなければ加えます。
   全プロジェクトで作業前に `INDEX.md` を開かせるには、
   [この文](../README.ja.md#作業の前にaiに目次を開かせる)を1回貼ります。

変わって見える点:

- 1.0.0から1.1.0: `promote`、`slim --archive`、`restore`、`decide` の採用は、記録と一緒に `INDEX.md` を
  更新し、なければ作ります。以前は `brain index` を実行するまで古いままでした。手で編集したあとは、今も `brain index` が必要です。
- 1.0.0から1.1.0: 読み取りのコマンドは、保存庫のフォルダがないと、探した場所を示して終了コード 1 で終わります。
  以前は一部のコマンド（`status`、`context`、`recall`、`validate`、`dedup`、`slim` の一覧表示）が、
  空の保存庫と同じ答えを出し、終了コード 0 でした。フォルダがあって中身が空の場合と、
  保存するコマンドがフォルダを作る動きは変わりません。
- 0.6〜0.8から: 作業で引き継ぎを表示しただけでは、受け取り済みになりません。実際に使ったものを
  `loop finish --used ID` で指定します（更新前に開始した作業も同じです）。終了済み作業の受け取り記録は残ります。
- 以前に `project: common` で保存した知見は、共通の知見として使えません。その知見の提案が未決なら、
  先に更新後の版で `decide 提案ID --project common --reject --apply` を実行して閉じます（提案IDは
  `status --project common --learning` に出ます）。ファイルは `inbox/` に残ります（0.8で却下すると保管されます）。
  下の直しのあと、`slim --project common --propose ID --reason 理由 --apply` で再提案します。ファイルのその行を
  `project: null` に直してください。すでに常時参照に選んでいた場合は `要再承認` と表示されるので、
  `slim --project common --add ID --remove ID --apply` で選び直します。

0.4.1、0.6.0、0.7.0、0.8.0と、タグのない0.5.0は、
[各版で作った合成の保存庫](../tests/test_upgrade.py)で確認しています。

## 復旧

- 書き込みの中断やロックの残り: [中断から復旧する](../README.ja.md#昇格スキル更新の中断から復旧する) に従います。
- 誤って保管した: [知見の保管と復元](../README.ja.md#知見の保管と復元)。
- `validate` が壊れたファイルを報告した: 表示されたファイルを、複製やGitの履歴から戻して、もう一度検査します。
  手で編集した内容をCLIは修復しません。

## 6つの決まりと確認している場所

どのテストもコマンドラインの入口を通ります。

| 決まり | CLIがすること | テスト |
|---|---|---|
| 1. 7件まで | 共通と個別を重複なく数え、8件目を拒否する | `test_slim`: `test_combined_cap_and_atomic_swap_preserve_original`、`test_common_update_checks_all_projects_and_deduplicates` |
| 2. 機械で守れることはテストや設定にする | CLIには判断できず、人が決める。テストにした教訓は `slim --archive ID --reason "テストにした" --apply` で全一覧から外す | `test_archive`: `test_roundtrip_excludes_all_views_and_preserves_raw_bytes` |
| 3. 1つ入れるなら1つ外す。無理に埋めない | `--add NEW --remove OLD` で一度に入れ替える。空でもよい | `test_slim`: `test_combined_cap_and_atomic_swap_preserve_original`、`test_empty_vault_and_existing_status_are_read_only` |
| 4. タスクが終わるたびに見直し、使われていないものから外す | `loop finish` が使用を記録して次の1手を示し、一覧に回数が出る。何を外すかは人が決める | `test_loop`: `test_usage_and_outcomes_are_real_and_idempotent`、`test_finish_guides_new_candidate_without_creating_proposal` |
| 5. 同じ1枚を見る。1件は1行 | `slim`、`loop begin`、`status --learning` が同じ行を表示する | `test_loop`: `test_shared_page_reads_the_same_before_and_inside_a_task` |
| 6. 理由を添えた案を1つ、人が決める | 未決の提案は1作品1件。`decide` は `--apply` が必要。候補がなければ提案しない | `test_decide`: `test_pending_max_one_and_changed_candidate`、`test_empty_slot_and_readonly_preview`。`test_loop`: `test_finish_without_candidate_needs_no_further_selection` |

承認の手順は運用上の決まりで、アクセス権限の制御ではありません。
