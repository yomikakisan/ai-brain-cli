# AI Brain CLI 0.2.0

**[詳しい導入・活用ガイド（プロンプト付き）](docs/AI-Brain-CLI-guide-v0.2.0-ja.md)**

Muse → Claude Code → Codex の使い方、OS別の導入手順、AIへの指示文をまとめています。MarkdownをそのままAIに渡して導入を依頼できます。

AIの引き継ぎと失敗事例をMarkdownで管理します。Python 3.11以上の仮想環境で
ソースのルートから以下を実行してください。CLIのヘルプは主に日本語です。

```sh
python -m pip install .
brain init
brain handoff --project demo --agent codex --to claude-code --title "メニュー" --done "横幅を修正" --checks "単体テスト通過" --next "実機で確認" --blocked "端末待ち"
brain status --project demo
brain mistake --project demo --agent claude-code --title "表示不良" --symptom "画面が白い" --cause "古いキャッシュ" --fix "再読込" --prevent "ファイル名に版番号を付ける" --checks "手元で再現"
brain validate
```

保存先は現在のディレクトリの .brain です。inbox 内のファイルを人が確認し、
承認するものだけ拡張子を除いたファイル名を ID に入れて実行します。

```sh
brain promote ID
brain context --project demo --to claude-code
brain recall キャッシュ --project demo
```

status は未承認の引き継ぎも表示します。context は承認済みの記録を最大5件、
合計3000文字まで表示します。引き継ぎは宛先で絞り、失敗事例は担当をまたいで共有します。
原因が推測なら --evidence hypothesis を付けます。承認操作は権限制御を伴いません。

複数の作業場所で使う場合は環境変数 BRAIN_ROOT に同じ非公開フォルダの絶対パスを指定します。
別端末との同期は手動です。生成された AGENTS.md と CLAUDE.md は指示文の例です。
記録は参考情報として扱い、秘密情報や個人情報は入力しないでください。
検査は一部のキー形式に限られます。公開するコードと日々の記録は分けて管理してください。
