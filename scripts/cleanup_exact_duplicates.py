"""Move exact duplicate copies to a recoverable folder, keeping one copy per hash."""

from __future__ import annotations

import argparse
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from apply_cleanup import apply_actions
from file_safety import latest_scan_for_source


def cleanup(source: Path, database: Path, apply: bool) -> None:
    source = source.resolve(strict=True)
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        scan_id = latest_scan_for_source(connection, source, require_hash=True)
        rows = connection.execute(
            "SELECT sha256, path, relative_path, size_bytes FROM media_files WHERE scan_id = ? AND sha256 IS NOT NULL ORDER BY sha256, relative_path",
            [scan_id],
        ).fetchall()
    by_hash = defaultdict(list)
    for digest, path, relative_path, size_bytes in rows:
        by_hash[digest].append({"path": path, "relative_path": relative_path, "size_bytes": size_bytes, "sha256": digest})
    groups, actions = [], []
    for copies in by_hash.values():
        if len(copies) < 2:
            continue
        identifier = f"exact-{len(groups) + 1}"
        keeper = copies[0]
        groups.append({"id": identifier, "kind": "exact duplicate", "members": copies, "recommended_keeper": keeper["path"]})
        actions.extend({
            "group_id": identifier, "source_path": copy["path"], "relative_path": copy["relative_path"],
            "expected_size_bytes": copy["size_bytes"], "expected_sha256": copy["sha256"],
            "keeper": keeper["relative_path"], "reason": "exact duplicate",
        } for copy in copies[1:])
    plan = {
        "source_root": str(source), "groups": groups, "actions": actions,
        "plan_id": f"exact-scan-{scan_id}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{uuid4().hex[:8]}",
    }
    recovery = source.parent / f"{source.name}-photo-curator-recovery"
    apply_actions(plan, actions, recovery, execute=apply)


def main() -> None:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=project / "data" / "photo_catalogue.db")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        cleanup(args.source, args.database, args.apply)
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"Cleanup stopped: {error}\n")


if __name__ == "__main__": main()
