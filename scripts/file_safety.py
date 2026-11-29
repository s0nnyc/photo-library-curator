"""Shared source, content, and destination checks for media moves."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from scan_media import sha256


def latest_scan_for_source(connection: sqlite3.Connection, source: Path, *, require_hash: bool = False) -> int:
    row = connection.execute(
        "SELECT scan_id, source_root, hash_contents FROM scan_runs "
        "WHERE completed_at IS NOT NULL ORDER BY scan_id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise ValueError("No completed scan is available. Scan this source first.")
    if Path(row[1]).resolve(strict=True) != source.resolve(strict=True):
        raise ValueError("Source does not match the latest scan. Select the correct database or scan this source again.")
    if require_hash and not row[2]:
        raise ValueError("The latest scan has no content hashes. Scan again with --hash before cleanup.")
    return row[0]


def validate_file(path: Path, root: Path, size: int, digest: str | None = None, modified_at: str | None = None) -> Path:
    if path.is_symlink():
        raise ValueError(f"Refusing a symbolic-link source: {path}")
    resolved = path.resolve(strict=True)
    try:
        resolved.relative_to(root.resolve(strict=True))
    except ValueError as error:
        raise ValueError(f"Refusing a path outside the source library: {path}") from error
    stat = resolved.stat()
    if not resolved.is_file() or stat.st_size != size:
        raise ValueError(f"File changed since analysis: {path}")
    if digest:
        if sha256(resolved) != digest:
            raise ValueError(f"File content changed since analysis: {path}")
    elif modified_at and datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat() != modified_at:
        raise ValueError(f"File modification time changed since analysis: {path}")
    return resolved


def destination_within(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as error:
        raise ValueError(f"Refusing a destination outside the intended folder: {path}") from error
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"Destination already exists: {path}")
    return resolved
