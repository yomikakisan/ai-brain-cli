"""知見ファイルの許可値と置き場所（仕様書 4・5章）。"""
from __future__ import annotations

import re

TYPES = ("knowledge", "lesson", "prompt", "workflow", "decision")
CATEGORIES = ("ai", "development", "game", "sns", "marketing", "monetization")
AGENTS = ("claude-code", "codex", "dots", "muse")
ADD_AGENTS = ("claude-code", "codex")  # brain add --draft で使う（Orca）
IMPORT_AGENTS = ("dots", "muse")  # brain add --from で使う
STATUSES = ("candidate", "active", "deprecated")
EVIDENCE = ("tested", "sourced", "observed", "hypothesis")
OUTCOMES = ("success", "failure")
SECTIONS = ("要点", "背景", "根拠・検証結果", "活用方法", "注意点")

# Front Matter の項目と書き出し順
FIELDS = (
    "id", "title", "agent", "type", "outcome", "category", "project", "status",
    "evidence", "created", "updated", "review_after", "tags", "sources", "related",
)
OPTIONAL_FIELDS = ("outcome", "project", "review_after")
REQUIRED_FIELDS = tuple(f for f in FIELDS if f not in OPTIONAL_FIELDS)

# 知見ファイルを置くディレクトリ（validate の対象）。templates・projects・profile・agents は対象外。
ENTRY_DIRS = ("inbox", "knowledge", "lessons", "prompts", "workflows", "decisions", "archive")

ID_RE = re.compile(
    rf"^({'|'.join(TYPES)})-(\d{{8}})-({'|'.join(AGENTS)})-([a-z0-9]{{6}})$"
)
PROJECT_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def dest_dir(meta: dict) -> str:
    """active の知見の置き場所（リポジトリルートからの相対パス、/ 区切り）。"""
    t = meta.get("type")
    if t == "knowledge":
        return f"knowledge/{meta.get('category')}"
    if t == "lesson":
        return f"lessons/{meta.get('outcome')}"
    return {"prompt": "prompts", "workflow": "workflows", "decision": "decisions"}[t]


def expected_dir(meta: dict) -> str:
    """status に応じた置き場所。"""
    status = meta.get("status")
    if status == "candidate":
        return "inbox"
    if status == "deprecated":
        return "archive"
    return dest_dir(meta)
