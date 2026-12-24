"""知見ファイルの読み書き。"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import yaml

from .schema import ENTRY_DIRS, FIELDS


class ParseError(Exception):
    pass


@dataclass
class Entry:
    path: Path
    rel: str  # ルートからの相対パス（/ 区切り）
    meta: dict
    body: str
    text: str

    @property
    def id(self) -> str:
        return str(self.meta.get("id") or "")


def read_text(path: Path) -> str:
    """BOM 付き・CRLF のファイルも同じに読む。"""
    text = path.read_text(encoding="utf-8-sig")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_text(text: str) -> tuple[dict, str]:
    if not text.startswith("---\n"):
        raise ParseError("先頭に YAML Front Matter（--- で始まる）がありません")
    end = text.find("\n---\n", 4)
    if end == -1:
        if text.endswith("\n---"):
            end = len(text) - 4
        else:
            raise ParseError("YAML Front Matter の終わり（---）がありません")
    raw = text[4:end]
    body = text[end + 5:]
    try:
        meta = yaml.safe_load(raw)
    except yaml.YAMLError as e:
        raise ParseError(f"YAML として読めません: {e}") from e
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        raise ParseError("YAML Front Matter が key: value の形ではありません")
    return meta, body


class _Dumper(yaml.SafeDumper):
    """同じ値（created と updated の日付など）を &id001 / *id001 の参照で書かない。"""

    def ignore_aliases(self, data) -> bool:
        return True


def dump_text(meta: dict, body: str) -> str:
    ordered = {k: meta[k] for k in FIELDS if k in meta}
    for k, v in meta.items():
        if k not in ordered:
            ordered[k] = v
    for k in ("created", "updated", "review_after"):
        v = ordered.get(k)
        if isinstance(v, str) and re.match(r"^\d{4}-\d{2}-\d{2}$", v):
            ordered[k] = date.fromisoformat(v)
    head = yaml.dump(ordered, Dumper=_Dumper, allow_unicode=True, sort_keys=False, default_flow_style=False)
    return "---\n" + head + "---\n" + body.lstrip("\n").rstrip("\n") + "\n"


def load(path: Path, root: Path) -> Entry:
    text = read_text(path)
    meta, body = parse_text(text)
    return Entry(path=path, rel=path.relative_to(root).as_posix(), meta=meta, body=body, text=text)


def entry_paths(root: Path) -> list[Path]:
    paths: list[Path] = []
    for d in ENTRY_DIRS:
        base = root / d
        if base.is_dir():
            paths.extend(p for p in base.rglob("*.md") if p.is_file()
                         and not (d == "archive" and p.relative_to(base).parts[0] == "records"))
    return sorted(paths)


def load_all(root: Path) -> tuple[list[Entry], list[tuple[str, str]]]:
    """全知見を読む。読めなかったものは (相対パス, 理由) で返す。"""
    entries, failures = [], []
    for p in entry_paths(root):
        try:
            entries.append(load(p, root))
        except (ParseError, UnicodeDecodeError) as e:
            failures.append((p.relative_to(root).as_posix(), str(e)))
    return entries, failures


def sections(body: str) -> dict[str, str]:
    """## 見出しごとの本文。"""
    result: dict[str, str] = {}
    current = None
    buf: list[str] = []
    for line in body.split("\n"):
        m = re.match(r"^##\s+(.+?)\s*$", line)
        if m and not line.startswith("###"):
            if current is not None:
                result[current] = "\n".join(buf).strip()
            current, buf = m.group(1), []
        elif re.match(r"^#\s", line):
            if current is not None:
                result[current] = "\n".join(buf).strip()
            current, buf = None, []
        elif current is not None:
            buf.append(line)
    if current is not None:
        result[current] = "\n".join(buf).strip()
    return result


def summary(body: str) -> str:
    return sections(body).get("要点", "")


def summary_line(body: str) -> str:
    for line in summary(body).split("\n"):
        line = line.strip().lstrip("-*・").strip()
        if line:
            return line
    return ""


def normalize_body(body: str) -> str:
    lines = [ln.rstrip() for ln in body.replace("\r\n", "\n").split("\n")]
    return "\n".join(lines).strip("\n")


def normalize_title(title: str) -> str:
    t = unicodedata.normalize("NFKC", str(title)).casefold()
    return "".join(ch for ch in t if ch.isalnum())
