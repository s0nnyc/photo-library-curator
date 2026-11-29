"""Move a generated cleanup recommendation into a recoverable bin."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from file_safety import destination_within, validate_file


def apply_actions(manifest: dict[str, object], actions: list[dict[str, object]], recovery_root: Path, execute: bool) -> Path:
    """Apply a supplied subset of a manifest's actions, always recoverably."""
    source_root = Path(manifest["source_root"]).resolve(strict=True)
    plan_id = str(manifest["plan_id"])
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", plan_id):
        raise ValueError("Invalid cleanup plan ID.")
    recovery_root = recovery_root.resolve()
    if recovery_root == source_root or source_root in recovery_root.parents:
        raise ValueError("Recovery must be outside the source library.")
    run_root = recovery_root / plan_id

    # Validate every member of every affected group, especially the kept copy.
    groups = {group["id"]: group for group in manifest.get("groups", [])}
    active_ids = {action["group_id"] for action in actions}
    if not active_ids <= groups.keys():
        raise ValueError("Move actions must belong to groups in this manifest.")
    members = {}
    for identifier in active_ids:
        for member in groups[identifier]["members"]:
            if not member.get("sha256"):
                raise ValueError("Content hashes are required for every affected copy and keeper. Rescan with --hash.")
            path = validate_file(Path(member["path"]), source_root, member["size_bytes"], member["sha256"])
            if Path(member["relative_path"]) != path.relative_to(source_root):
                raise ValueError("Member path does not match its relative path.")
            if path in members:
                raise ValueError("A file belongs to more than one affected group.")
            members[path] = (identifier, member)

    prepared: list[tuple[Path, Path, dict[str, object]]] = []
    selected_sources: set[Path] = set()
    for action in actions:
        source = validate_file(Path(action["source_path"]), source_root, action["expected_size_bytes"], action.get("expected_sha256"))
        relative = source.relative_to(source_root)
        if Path(action["relative_path"]) != relative:
            raise ValueError("Action path does not match its relative path.")
        if source not in members or members[source][0] != action["group_id"]:
            raise ValueError("Action is not a member of its declared group.")
        member = members[source][1]
        if action.get("expected_sha256") != member["sha256"] or action["expected_size_bytes"] != member["size_bytes"]:
            raise ValueError("Action content does not match the reviewed group.")
        if source in selected_sources:
            raise ValueError("A cleanup action selects the same file twice.")
        selected_sources.add(source)
        destination = destination_within(run_root / relative, run_root)
        prepared.append((source, destination, action))

    if not execute:
        print(f"Dry run: {len(actions)} files would move to {run_root}")
        print("No files moved. Execution requires explicit approval.")
        return run_root
    if not prepared:
        print("No files selected for recovery. Nothing changed.")
        return run_root
    # Reserve this run before any move. Concurrent/repeated approvals cannot reuse it.
    run_root.mkdir(parents=True, exist_ok=False)

    moved: list[dict[str, str]] = []

    def write_log() -> None:
        log = {"created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "moves": moved}
        temporary = run_root / "undo_log.json.tmp"
        temporary.write_text(json.dumps(log, indent=2) + "\n", encoding="utf-8")
        temporary.replace(run_root / "undo_log.json")

    write_log()
    try:
        for source, destination, action in prepared:
            validate_file(source, source_root, action["expected_size_bytes"], action["expected_sha256"])
            destination_within(destination, run_root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(source), str(destination))
            moved.append({"source": str(source), "recovery_path": str(destination)})
            # A log after every move makes an interrupted run recoverable.
            write_log()
    except BaseException:
        if moved:
            write_log()
        raise
    print(f"Moved {len(moved)} files to {run_root}")
    print(f"Undo log: {run_root / 'undo_log.json'}")
    return run_root


def apply(manifest_path: Path, recovery_root: Path, execute: bool) -> Path:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    return apply_actions(manifest, manifest["actions"], recovery_root, execute)


def main() -> None:
    project_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=project_root / "data" / "ai_cleanup_manifest.json")
    parser.add_argument("--recovery-root", type=Path)
    parser.add_argument("--apply", action="store_true", help="Perform the recoverable move; otherwise only show a dry run.")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    source_root = Path(manifest["source_root"]).resolve(strict=True)
    recovery_root = args.recovery_root or source_root.parent / f"{source_root.name}-photo-curator-recovery"
    apply(args.manifest, recovery_root, args.apply)


if __name__ == "__main__":
    main()
