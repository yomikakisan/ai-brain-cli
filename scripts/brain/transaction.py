"""Recoverable file changes for promotion and generated references.

The vault is trusted local storage. The journal preserves original bytes,
including BOM/CRLF, and recovery refuses changed files or unsafe paths.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path, PurePosixPath
import stat
import time
import uuid

from . import schema

LOCK = ".brain-transaction.lock"
JOURNAL = ".brain-transaction.json"
INTERRUPTED = "Interrupted transaction; use brain recover --rollback"
BUSY = "Vault busy or interrupted; inspect the transaction lock"
WAIT = 3.0  # seconds to wait for another short read or write
PAUSE = 0.05
SHARING = (32, 33)  # Windows: sharing violation, lock violation


def _safe(root: Path, rel: str) -> Path:
    if not isinstance(rel, str) or "\\" in rel:
        raise ValueError("Invalid transaction path")
    p = PurePosixPath(rel)
    if p.is_absolute() or not p.parts or ".." in p.parts or p.as_posix() != rel:
        raise ValueError("Invalid transaction path")
    target = root
    for part in p.parts:
        target /= part
        if target.is_symlink():
            raise ValueError(f"Unsafe transaction path: {rel}")
    if target.exists() and not target.is_file():
        raise ValueError(f"Not a regular file: {rel}")
    return target


def _allowed(rel: str) -> bool:
    if not isinstance(rel, str) or "\\" in rel:
        return False
    if rel == "INDEX.md":
        return True
    p = PurePosixPath(rel)
    if len(p.parts) == 3 and p.parts[0] == "skills":
        return (len(p.parts[1]) <= 64 and bool(schema.PROJECT_RE.fullmatch(p.parts[1]))
                and p.name in ("SKILL.md", "references.md"))
    if len(p.parts) == 4 and p.parts[:2] == ("state", "projects"):
        return bool(schema.PROJECT_RE.fullmatch(p.parts[2])) and p.name == "focus.json"
    if len(p.parts) == 5 and p.parts[:2] == ("state", "projects") and p.parts[3] == "tasks":
        return (bool(schema.PROJECT_RE.fullmatch(p.parts[2])) and p.parts[2] != "common"
                and p.suffix == ".json" and bool(schema.PROJECT_RE.fullmatch(p.stem)))
    if len(p.parts) == 5 and p.parts[:2] == ("state", "projects") and p.parts[3] == "proposals":
        return (bool(schema.PROJECT_RE.fullmatch(p.parts[2])) and p.suffix == ".json"
                and len(p.stem) == 32 and all(c in "0123456789abcdef" for c in p.stem))
    if len(p.parts) == 3 and p.parts[:2] == ("archive", "records"):
        return p.suffix in (".original", ".json") and bool(schema.ID_RE.fullmatch(p.stem))
    parents = {"inbox", "prompts", "workflows", "decisions"}
    parents.update(f"knowledge/{c}" for c in schema.CATEGORIES)
    parents.update(f"lessons/{c}" for c in schema.OUTCOMES)
    return (p.parent.as_posix() in parents and p.suffix == ".md"
            and bool(schema.ID_RE.fullmatch(p.stem)))


def _encode(data: bytes | None):
    return None if data is None else base64.b64encode(data).decode("ascii")


def _decode(data):
    if data is None:
        return None
    if not isinstance(data, str):
        raise ValueError("Invalid journal bytes")
    return base64.b64decode(data, validate=True)


def _in_use(error, path):
    """True only if another process has the file open, which passes by itself."""
    code = getattr(error, "winerror", None)  # Only Windows sets it.
    if code in SHARING:
        return True
    # Replacing an open file is reported as "access denied", like a missing
    # permission. Renaming the file to itself tells the two apart.
    try:
        if code != 5 or path.stat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY:
            return False
        os.rename(path, path)
    except OSError as probe:
        return probe.winerror in SHARING
    return True  # It was closed in the meantime.


def _patient(action, path):
    """Repeat a replace or delete that Windows refuses while path is in use."""
    deadline = time.monotonic() + WAIT
    while True:
        try:
            return action()
        except PermissionError as error:
            if time.monotonic() >= deadline or not _in_use(error, path):
                raise
            time.sleep(PAUSE)


def _read(path):
    return path.read_bytes() if path.exists() else None


def _atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    # tempfile can retry forever in a folder Windows does not let us write to.
    tmp = path.parent / ("tmp" + uuid.uuid4().hex)
    try:
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _patient(lambda: tmp.replace(path), path)
    finally:
        tmp.unlink(missing_ok=True)


def _set(path, data):
    if data is None:
        _patient(lambda: path.unlink(missing_ok=True), path)
    else:
        _atomic_write(path, data)


def _identity(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_ino, info.st_mtime_ns, info.st_size


def check_idle(root, recovering=False):
    lock = _safe(root, LOCK)
    journal = _safe(root, JOURNAL)
    deadline = time.monotonic() + WAIT
    while True:
        # A writer holds the lock for as long as its journal exists. So only the
        # same journal seen before and after a missing lock was left behind.
        left = _identity(journal)
        if not lock.exists():
            if recovering or left is None:
                return
            if _identity(journal) == left:
                raise ValueError(INTERRUPTED)
        elif time.monotonic() >= deadline:
            raise ValueError(BUSY)
        else:
            time.sleep(PAUSE)


def _create(path):
    return os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)


def _can_create(folder):
    probe = folder / (LOCK + uuid.uuid4().hex)
    try:
        os.close(_create(probe))
    except PermissionError:
        return False
    probe.unlink(missing_ok=True)
    return True


def _acquire(lock):
    deadline = time.monotonic() + WAIT
    while True:
        try:
            return _create(lock)
        except FileExistsError as exc:
            if time.monotonic() >= deadline:
                raise ValueError(BUSY) from exc
        except PermissionError:
            # Windows refuses the name while the previous lock is going away.
            if os.name != "nt" or time.monotonic() >= deadline or not _can_create(lock.parent):
                raise
        time.sleep(PAUSE)


@contextmanager
def locked(root, dry_run=False, recovering=False):
    if dry_run:
        check_idle(root, recovering)
        yield
        return
    root.mkdir(parents=True, exist_ok=True)
    lock = _safe(root, LOCK)
    fd = _acquire(lock)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(str(os.getpid()))
        if _safe(root, JOURNAL).exists() and not recovering:
            raise ValueError(INTERRUPTED)
        yield
    finally:
        _patient(lambda: lock.unlink(missing_ok=True), lock)


def _validated_rows(root, rows):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Invalid journal")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"path", "old", "new"}:
            raise ValueError("Invalid journal row")
        rel = row["path"]
        if not _allowed(rel) or rel in seen:
            raise ValueError("Invalid journal path")
        seen.add(rel)
        _safe(root, rel)
        _decode(row["old"])
        _decode(row["new"])
    return rows


def _check_recovery(root, rows):
    for row in rows:
        path = _safe(root, row["path"])
        if _read(path) not in (_decode(row["old"]), _decode(row["new"])):
            raise ValueError("Recovery conflict: " + row["path"])


def _restore(root, rows, dry_run=False, out=lambda *_: None):
    _check_recovery(root, rows)
    for row in reversed(rows):
        path = _safe(root, row["path"])
        old = _decode(row["old"])
        if _read(path) != old:
            out(("[dry-run] " if dry_run else "") + "Restore: " + row["path"])
            if not dry_run:
                _set(path, old)


def apply(root, changes, dry_run, out):
    """Called while holding the vault lock. Values are bytes or deletion."""
    rows = []
    for path, new in changes.items():
        rel = path.relative_to(root).as_posix()
        if not _allowed(rel):
            raise ValueError("Invalid transaction path: " + rel)
        path = _safe(root, rel)
        old = _read(path)
        if old != new:
            rows.append(dict(path=rel, old=_encode(old), new=_encode(new)))
    if not rows:
        return
    if dry_run:
        for row in rows:
            out("[dry-run] " + row["path"])
        return
    journal = _safe(root, JOURNAL)
    _atomic_write(journal, json.dumps(rows, ensure_ascii=True).encode("utf-8"))
    try:
        for row in rows:
            _set(_safe(root, row["path"]), _decode(row["new"]))
    except (OSError, ValueError):
        # If rollback itself fails or conflicts, retain the journal and
        # refuse further CLI operations until recovery is explicitly done.
        _restore(root, rows)
        _patient(journal.unlink, journal)
        raise
    _patient(journal.unlink, journal)


def recover(root, dry_run, out):
    journal = _safe(root, JOURNAL)
    if not journal.exists():
        raise ValueError("No interrupted transaction")
    rows = _validated_rows(root, json.loads(journal.read_text(encoding="utf-8")))
    _restore(root, rows, dry_run, out)
    if not dry_run:
        _patient(journal.unlink, journal)
        out("Recovery completed")
