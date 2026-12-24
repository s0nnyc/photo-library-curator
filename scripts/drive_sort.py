"""Plan how to sort a Proton Drive folder, from Proton's own listing and without downloading.

This reads only. It runs `proton-drive filesystem list`, which uses the sign-in saved by
`proton-drive auth login`, and writes a plan file. Nothing in Proton Drive is changed.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from scan_media import date_from_filename, filename_group, media_kind
from sort_library import album_years, destination_folder, path_key, related_files, unique_destinations

LIST_TIMEOUT = 600
RETRY_WAITS = (10, 60, 180)  # seconds before the second, third and fourth try of one listing
SIGN_IN = 'If you are not signed in, run "proton-drive auth login" once.'


class ToolFailure(ValueError):
    """proton-drive ran but did not answer usefully; trying again may help."""


def run_tool(tool: str, arguments: list[str]) -> str:
    """Run proton-drive and return what it printed."""
    program = shutil.which(tool)
    if not program:
        raise ValueError(f"The program {tool} was not found. Install Proton's command-line tool or pass --tool.")
    try:
        done = subprocess.run(
            [program, *arguments], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=LIST_TIMEOUT, stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as error:
        raise ToolFailure(f"proton-drive gave no answer after {LIST_TIMEOUT} seconds.") from error
    if done.returncode:
        # The tool may frame its message with lines of ==== or ----; keep the lines that say something.
        lines = [line.strip() for line in (done.stderr.strip() or done.stdout.strip()).splitlines()]
        said = [line for line in lines if any(character.isalnum() for character in line)]
        detail = " | ".join(said[-4:])[:600] or "no message"
        if "not found" in detail.lower():
            raise ValueError(f"proton-drive failed: {detail}. Check the folder name, including capital letters.")
        raise ToolFailure(f"proton-drive failed: {detail}. {SIGN_IN}")
    return done.stdout


def patiently(run, tool: str, arguments: list[str]) -> str:
    """Run proton-drive, trying again after a pause when it fails for a passing reason."""
    for wait in (*RETRY_WAITS, None):
        try:
            return run(tool, arguments)
        except ToolFailure as error:
            if wait is None:
                raise
            print(f"{error}\nTrying again in {wait} seconds.", flush=True)
            time.sleep(wait)
    raise AssertionError("unreachable")


def field(mapping: object, *names: str) -> object:
    """Read nested metadata whatever letter case the keys use."""
    for name in names:
        if not isinstance(mapping, dict):
            return None
        mapping = next((value for key, value in mapping.items() if str(key).casefold() == name), None)
    return mapping


def capture_time(value: object) -> str | None:
    """Return Proton's stored capture time as the wall-clock time it was written with."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value[:19]).isoformat()
    except ValueError:
        return None


def number(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def list_folder(tool: str, drive_path: str, run=run_tool) -> tuple[list[str], list[dict[str, object]], int]:
    """Return the folder names, file details and unreadable entries of one Drive folder."""
    output = patiently(run, tool, ["filesystem", "list", "--json", drive_path])
    try:
        # The list itself, whatever notice is printed around it.
        nodes = json.loads(output[output.index("["):output.rindex("]") + 1])
    except ValueError as error:
        raise ValueError(f"The listing of {drive_path} could not be read. {SIGN_IN}") from error
    folders: list[str] = []
    files: list[dict[str, object]] = []
    unreadable = 0
    for node in nodes:
        name = field(node, "name", "value") if field(node, "name", "ok") else None
        kind = field(node, "type")
        if not isinstance(name, str) or not name or name in {".", ".."} or "/" in name or "\\" in name or kind not in {"file", "folder"}:
            unreadable += 1
            continue
        if kind == "folder":
            folders.append(name)
            continue
        revision = field(node, "activerevision")
        metadata = field(revision, "claimedadditionalmetadata")
        size = field(revision, "claimedsize")
        files.append({
            "name": name,
            "uid": field(node, "uid"),
            "size_bytes": size if isinstance(size, int) else None,
            "sha1": field(revision, "claimeddigests", "sha1"),
            "captured_at": capture_time(field(metadata, "camera", "capturetime")),
            "latitude": number(field(metadata, "location", "latitude")),
            "longitude": number(field(metadata, "location", "longitude")),
            "duration_seconds": number(field(metadata, "media", "duration")),
        })
    return sorted(folders), sorted(files, key=lambda item: str(item["name"])), unreadable


def list_drive(tool: str, root: str, run=run_tool) -> tuple[list[dict[str, object]], int]:
    """List every file under a Drive folder, one folder at a time."""
    rows: list[dict[str, object]] = []
    unreadable = 0
    waiting = [""]
    while waiting:
        inside = waiting.pop()
        folders, files, skipped = list_folder(tool, f"{root}/{inside}" if inside else root, run)
        unreadable += skipped
        waiting.extend(f"{inside}/{name}" if inside else name for name in reversed(folders))
        for item in files:
            name = str(item.pop("name"))
            relative = f"{inside}/{name}" if inside else name
            kind = media_kind(PurePosixPath(name).suffix.lower())
            stored = item["captured_at"]
            named = None if stored or kind not in {"image", "video"} else date_from_filename(name)
            rows.append({
                **item, "path": f"{root}/{relative}", "relative_path": relative, "media_kind": kind,
                "filename_group": filename_group(name, kind), "captured_at": stored or named,
                "date_source": "proton" if stored else "file name" if named else None,
                "nearest_city": None, "country_code": None,
            })
        print(f"Listed {len(rows):,} files so far ({inside or 'top folder'})", flush=True)
    return rows, unreadable


def add_places(rows: list[dict[str, object]], cities: Path, max_city_distance: float) -> None:
    from enrich_locations import load_cities, nearest_cities

    located = [row for row in rows if row["latitude"] is not None and row["longitude"] is not None]
    if not located:
        return
    vectors, labels = load_cities(cities)
    found = nearest_cities([(row["latitude"], row["longitude"]) for row in located], vectors, labels)
    for row, (city, country, distance) in zip(located, found, strict=True):
        if distance <= max_city_distance:
            row["nearest_city"], row["country_code"] = city, country


def build_plan(root: str, rows: list[dict[str, object]], unreadable: int = 0) -> dict[str, object]:
    """Decide where each file would go. The same rules as sorting a folder on disk."""
    base = PurePosixPath(root)
    taken = {path_key(PurePosixPath(str(row["path"]))) for row in rows}
    occupied: set[str] = set()
    groups = related_files(rows)
    years = album_years(groups)
    # A Drive folder that an earlier sort filled has years at its top and no Photos folder.
    tops = [PurePosixPath(str(row["relative_path"])).parts[0] for row in rows]
    by_year = sum(bool(re.fullmatch(r"\d{4}|Unknown date", top)) for top in tops)
    flat = not {"Photos", "Videos"} & set(tops) and by_year * 2 > len(rows)
    moves: list[dict[str, object]] = []
    folders: Counter[str] = Counter()
    routes: Counter[tuple[str, str]] = Counter()
    for group in groups:
        origins = [PurePosixPath(str(row["path"])) for row in group]
        targets = unique_destinations(
            destination_folder(base, group, years, category_folders=not flat), origins, occupied, exists=lambda path: path_key(path) in taken,
        )
        for origin, target, row in zip(origins, targets, group, strict=True):
            folders[str(target.parent.relative_to(base))] += 1
            if origin != target:
                routes[(str(origin.parent.relative_to(base)), str(target.parent.relative_to(base)))] += 1
                moves.append({
                    "source": str(origin), "destination": str(target), "uid": row["uid"],
                    "size_bytes": row["size_bytes"], "sha1": row["sha1"],
                })

    media = [row for row in rows if row["media_kind"] in {"image", "video"}]
    copies: dict[object, list[dict[str, object]]] = defaultdict(list)
    for row in media:
        if row["sha1"]:
            copies[row["sha1"]].append(row)
    extra = [row for same in copies.values() for row in same[1:]]
    return {
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "drive_root": root,
        "summary": {
            "files": len(rows),
            "photos": sum(row["media_kind"] == "image" for row in rows),
            "videos": sum(row["media_kind"] == "video" for row in rows),
            "date_from_proton": sum(row["date_source"] == "proton" for row in media),
            "date_from_file_name": sum(row["date_source"] == "file name" for row in media),
            "no_date": sum(row["date_source"] is None for row in media),
            "with_place": sum(row["nearest_city"] is not None for row in media),
            "with_fingerprint": sum(bool(row["sha1"]) for row in media),
            "exact_copies": len(extra),
            "exact_copy_bytes": sum(int(row["size_bytes"] or 0) for row in extra),
            "unreadable_entries": unreadable,
            "files_to_move": len(moves),
        },
        "years_at_top": flat,
        "folders": dict(sorted(folders.items())),
        "routes": [{"from": start, "to": end, "files": count} for (start, end), count in routes.most_common()],
        "moves": moves,
    }


def describe(plan: dict[str, object], shown: int = 40) -> None:
    summary = plan["summary"]
    media = summary["photos"] + summary["videos"]
    print(f"\nFiles: {summary['files']:,} (photos {summary['photos']:,}, videos {summary['videos']:,}).")
    print(f"Date taken stored by Proton: {summary['date_from_proton']:,} of {media:,}. "
          f"From the file name: {summary['date_from_file_name']:,}. No date: {summary['no_date']:,}.")
    print(f"With a town from GPS: {summary['with_place']:,}.")
    print(f"Exact copies of another file: {summary['exact_copies']:,} ({summary['exact_copy_bytes'] / 1024**3:.2f} GiB), "
          f"judged from the fingerprint Proton stores for {summary['with_fingerprint']:,} files. They are only counted here.")
    if summary["unreadable_entries"]:
        print(f"Entries Proton could not name, left alone: {summary['unreadable_entries']:,}.")
    print(f"Files that would move: {summary['files_to_move']:,}. Nothing has been moved.")
    if plan["years_at_top"]:
        print("This folder is already sorted by year, so the year folders stay at its top.")
    if plan["routes"]:
        print(f"\nWhere the moved files go (the {min(shown, len(plan['routes']))} largest of {len(plan['routes']):,} routes):")
        for route in plan["routes"][:shown]:
            print(f"  {route['files']:>7,}  {route['from']}  ->  {route['to']}")
    folders = sorted(plan["folders"].items(), key=lambda item: (-item[1], item[0]))
    print(f"\nFolders after sorting ({len(folders):,}; the {min(shown, len(folders))} largest):")
    for folder, count in folders[:shown]:
        print(f"  {count:>7,}  {folder}")


def main() -> None:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="List a Drive folder and write where each file would go; changes nothing")
    plan.add_argument("--drive", required=True, help="Drive folder to sort, for example /my-files/pictures")
    plan.add_argument("--plan", type=Path, default=project / "data" / "drive_sort_plan.json")
    plan.add_argument("--cities", type=Path, default=project / ".cache" / "geonames" / "cities500.txt")
    plan.add_argument("--no-places", action="store_true", help="Do not turn GPS positions into town names")
    plan.add_argument("--max-city-distance", type=float, default=75)
    plan.add_argument("--tool", default="proton-drive", help="Name or path of Proton's command-line tool")
    args = parser.parse_args()
    root = "/" + args.drive.strip("/")
    try:
        if not args.no_places and not args.cities.is_file():
            raise ValueError("The town list is missing. Run scripts/download_geodata.py first, or add --no-places.")
        rows, unreadable = list_drive(args.tool, root)
        if not args.no_places:
            add_places(rows, args.cities, args.max_city_distance)
        result = build_plan(root, rows, unreadable)
        args.plan.parent.mkdir(parents=True, exist_ok=True)
        args.plan.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except (ValueError, OSError) as error:
        parser.exit(1, f"Planning stopped: {error}\n")
    describe(result)
    print(f"\nPlan written to {args.plan}")


if __name__ == "__main__":
    main()
