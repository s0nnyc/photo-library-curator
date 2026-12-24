"""Put files back where they were, using the undo log of a sort or cleanup run."""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from file_safety import destination_within


def inside(path: Path, roots: list[Path]) -> bool:
    return any(root in path.resolve().parents for root in roots)


def undo(source: Path, log: Path, apply: bool) -> tuple[int, int]:
    """Return how many files moved back (or would) and how many need attention."""
    source = source.resolve(strict=True)
    recovery = source.parent / f"{source.name}-photo-curator-recovery"
    entries = json.loads(log.read_text(encoding="utf-8"))["moves"]
    # Sorting logs a "destination", cleanup logs a "recovery_path". Newest move first.
    moves = [
        (Path(entry.get("destination") or entry["recovery_path"]), Path(entry["source"]))
        for entry in reversed(entries)
    ]
    for current, original in moves:
        if not inside(original, [source]) or not inside(current, [source, recovery]):
            raise ValueError(f"The undo log does not belong to this library: {original}")

    returned = problems = already = 0
    emptied: set[Path] = set()
    for current, original in moves:
        if current.is_symlink() or not current.is_file():
            if original.is_file():
                already += 1
            else:
                problems += 1
                print(f"MISSING {current}")
            continue
        if original.exists() or original.is_symlink():
            problems += 1
            print(f"SKIP {current}: another file is now at {original}")
            continue
        if apply:
            destination_within(original, source)
            original.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(current), str(original))
            emptied.add(current.parent)
        else:
            print(f"  {current} -> {original}")
        returned += 1

    # Remove only folders that this undo emptied, never the library itself.
    for folder in emptied:
        while inside(folder, [source]) and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent

    print(f"{'Moved back' if apply else 'Dry run: would move back'} {returned:,} files; "
          f"{already:,} already in place; {problems:,} need attention.")
    if not apply:
        print("No files moved. Add --apply to move them back.")
    elif returned:
        print("Scan the library again before the next sort or cleanup.")
    return returned, problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="The library that was sorted or cleaned")
    parser.add_argument("--log", type=Path, required=True, help="Path to the undo_log.json of that run")
    parser.add_argument("--apply", action="store_true", help="Move the files back; otherwise only show what would happen")
    args = parser.parse_args()
    try:
        _, problems = undo(args.source, args.log, args.apply)
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f"Undo stopped: {error}\n")
    if problems:
        parser.exit(1)


if __name__ == "__main__":
    main()
