"""Automatically reorganize a scanned library by media type, date, and album or offline location."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from file_safety import destination_within, latest_scan_for_source, validate_file
from scan_media import IMAGE_EXTENSIONS, RAW_EXTENSIONS, SIDECAR_EXTENSIONS, VIDEO_EXTENSIONS


def safe_name(value: str) -> str:
    return "".join("_" if character in '/\\\0' else character for character in value).strip() or "Unknown"


# Folder names that devices, apps and this organiser create; they are not albums.
GENERIC_FOLDERS = {
    "camera", "camera roll", "dcim", "download", "downloads", "edits and sidecars", "empty files",
    "images", "movies", "no location", "other files", "photos", "pictures", "screenshots", "sent",
    "unknown date", "videos", "whatsapp", "whatsapp images", "whatsapp video", "media",
    "fotky", "fotoaparát", "obrázky", "snímky obrazovky", "stiahnuté", "videá",
}
CAMERA_FOLDER = re.compile(r"\d{3}[a-z0-9_]{5}")  # 100APPLE, 101CANON, 102_PANA
DATE_FOLDER = re.compile(r"[\d\s._-]+")  # 2019, 2019-07, 07
PLACE_FOLDER = re.compile(r"(.+) \(([A-Z]{2})\)")  # Bratislava (SK), written by this organiser
LIVE_PHOTO_SECONDS = 5


def is_generic(folder: str) -> bool:
    name = unicodedata.normalize("NFC", folder).casefold().strip()
    return name in GENERIC_FOLDERS or bool(CAMERA_FOLDER.fullmatch(name) or DATE_FOLDER.fullmatch(name))


def organised(folders: tuple[str, ...]) -> tuple[str | None, str | None, tuple[str, ...]]:
    """Split folders an earlier sort made into (year, place label, the folders below them).

    Both `Photos/2019/Riga (LV)/` and, when the library is the old `Photos` folder itself,
    `2019/Riga (LV)/` are recognised. `Unknown date` and `No location` come back as None.
    """
    start = 1 if folders and folders[0] in {"Photos", "Videos"} else 0
    if len(folders) <= start or not re.fullmatch(r"\d{4}|Unknown date", folders[start]):
        return None, None, folders
    year = folders[start] if folders[start] != "Unknown date" else None
    rest = folders[start + 1:]
    if rest and (rest[0] == "No location" or PLACE_FOLDER.fullmatch(rest[0])):
        return year, rest[0] if rest[0] != "No location" else None, rest[1:]
    return year, None, rest


def album_folders(relative_path: Path) -> tuple[str, ...]:
    """Return the folders a person named, without device, date and place folders."""
    # In an organised library a place label is ours; anything below it is an album.
    albums = [folder for folder in organised(relative_path.parts[:-1])[2] if not is_generic(folder)]
    if albums and (place := PLACE_FOLDER.fullmatch(albums[0])):
        # An album called "Trip (SK)" must not look like a place label next time.
        albums[0] = f"{place[1]} - {place[2]}"
    return tuple(albums)


def base_name(filename: str) -> str:
    """Return the shared part of related names: IMG_1.HEIC, IMG_1.MOV, IMG_1.NEF.xmp."""
    path = Path(filename)
    if path.suffix.lower() in SIDECAR_EXTENSIONS and Path(path.stem).suffix.lower() in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
        return Path(path.stem).stem
    return path.stem


def path_key(path: Path) -> str:
    """Compare names as Windows and macOS do, where IMG.JPG and img.jpg are one file."""
    return unicodedata.normalize("NFC", str(path)).casefold()


def unique_destinations(directory: Path, currents: list[Path], occupied: set[str], exists=Path.exists) -> list[Path]:
    """Name related files together, so a collision renames all of them the same way.

    `exists` answers whether a path is already taken; Proton Drive planning passes its own.
    """
    number = 1
    while True:
        marker = "" if number == 1 else f"__{number}"
        candidates = []
        for current in currents:
            base = base_name(current.name)
            candidates.append(directory / f"{base}{marker}{current.name[len(base):]}")
        if not any(
            path_key(candidate) in occupied or (exists(candidate) and candidate != current)
            for candidate, current in zip(candidates, currents, strict=True)
        ):
            occupied.update(path_key(candidate) for candidate in candidates)
            return candidates
        number += 1


def related_files(rows: list[sqlite3.Row]) -> list[list[sqlite3.Row]]:
    """Group a photo with its RAW original, Live Photo clip and edit files; the photo is first."""
    by_name: dict[tuple[Path, str], list[sqlite3.Row]] = defaultdict(list)
    groups: list[list[sqlite3.Row]] = []
    for row in rows:
        if row["size_bytes"] == 0 or row["media_kind"] == "other":
            groups.append([row])
            continue
        path = Path(row["relative_path"])
        by_name[(path.parent, base_name(path.name).casefold())].append(row)

    def is_raw(row: sqlite3.Row) -> bool:
        return Path(row["path"]).suffix.lower() in RAW_EXTENSIONS

    for members in by_name.values():
        images = sorted((row for row in members if row["media_kind"] == "image"), key=is_raw)
        videos = [row for row in members if row["media_kind"] == "video"]
        main = (images or videos or members)[0]
        group = [main]
        for row in members:
            if row is main:
                continue
            clip = row["media_kind"] == "video" and images and (row["duration_seconds"] or 0) <= LIVE_PHOTO_SECONDS
            if row["media_kind"] == "sidecar" or clip or (row["media_kind"] == "image" and is_raw(row)):
                group.append(row)
            else:
                # Same name but a photo or long video in its own right.
                groups.append([row])
        groups.append(group)
    return groups


def capture_year(group: list[sqlite3.Row]) -> str | None:
    return next((row["captured_at"][:4] for row in group if row["captured_at"]), None)


def album_years(groups: list[list[sqlite3.Row]]) -> dict[tuple[str, ...], str]:
    """Return the year of each album whose dated files all agree on one."""
    years: dict[tuple[str, ...], set[str]] = defaultdict(set)
    for group in groups:
        if year := capture_year(group):
            years[album_folders(Path(group[0]["relative_path"]))].add(year)
    return {album: found.pop() for album, found in years.items() if album and len(found) == 1}


def destination_folder(
    root: Path, group: list[sqlite3.Row], years: dict[tuple[str, ...], str], *, category_folders: bool = True,
) -> Path:
    """Return the folder a photo and its related files belong in.

    Without `category_folders` the library is itself the photo folder: years sit at its top.
    """
    row = group[0]
    kind = row["media_kind"]
    if row["size_bytes"] == 0:
        return root / "Other files" / "Empty files"
    if kind == "sidecar":
        return root / "Edits and sidecars"
    if row["filename_group"] == "screenshot":
        return root / "Screenshots"
    if kind not in {"image", "video"}:
        return root / "Other files"
    base = root / ("Photos" if kind == "image" else "Videos") if category_folders else root
    relative = Path(row["relative_path"])
    album = album_folders(relative)
    # What an earlier sort worked out is kept when nothing better is known now.
    old_year, old_place, _ = organised(relative.parts[:-1])
    year = capture_year(group) or years.get(album) or old_year or "Unknown date"
    if album:
        return (base / year).joinpath(*album)
    located = next((member for member in group if member["nearest_city"]), None)
    place = old_place or (safe_name(f"{located['nearest_city']} ({located['country_code']})") if located else "No location")
    return base / year / place


def sort(source: Path, database: Path, apply: bool) -> tuple[int, Path]:
    source = source.resolve(strict=True)
    with sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        scan_id = latest_scan_for_source(connection, source)
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'media_locations'").fetchone():
            raise ValueError("The latest scan has no GPS enrichment. Run scripts/enrich_locations.py before sorting.")
        rows = connection.execute(
            """
            SELECT media.path, media.relative_path, media.media_kind, media.filename_group, media.size_bytes, media.captured_at,
                   media.duration_seconds,
                   media.sha256, media.modified_at,
                   location.nearest_city, location.country_code
            FROM media_files AS media LEFT JOIN media_locations AS location
              ON location.scan_id = media.scan_id AND location.path = media.path
            WHERE media.scan_id = ? ORDER BY media.relative_path
            """,
            [scan_id],
        ).fetchall()
    occupied: set[str] = set()
    moves: list[tuple[Path, Path, sqlite3.Row]] = []
    groups = related_files(rows)
    years = album_years(groups)
    for group in groups:
        origins = []
        for row in group:
            origin = validate_file(Path(row["path"]), source, row["size_bytes"], row["sha256"], row["modified_at"])
            if Path(row["relative_path"]) != origin.relative_to(source):
                raise ValueError("Catalogue path does not match its relative path.")
            origins.append(origin)
        targets = unique_destinations(destination_folder(source, group, years), origins, occupied)
        for origin, target, row in zip(origins, targets, group, strict=True):
            if origin.resolve() != target.resolve():
                destination_within(target, source)
                moves.append((origin, target, row))

    run_id = datetime.now(timezone.utc).strftime("sort-%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    undo_root = source.parent / f"{source.name}-photo-curator-undo" / run_id
    if not apply:
        print(f"Dry run: {len(moves):,} files would be reorganized directly inside {source}")
        for origin, target, _ in moves:
            print(f"  {origin.relative_to(source)} -> {target.relative_to(source)}")
        print(f"Undo log would be written to {undo_root / 'undo_log.json'}")
        return len(moves), undo_root

    if not moves:
        print("No files need reorganizing.")
        return 0, undo_root
    undo_root.mkdir(parents=True, exist_ok=False)
    completed: list[dict[str, str]] = []
    def write_log() -> None:
        temporary = undo_root / "undo_log.json.tmp"
        temporary.write_text(json.dumps({"created_at": datetime.now(timezone.utc).isoformat(), "moves": completed}, indent=2) + "\n", encoding="utf-8")
        temporary.replace(undo_root / "undo_log.json")
    write_log()
    for number, (origin, target, row) in enumerate(moves, start=1):
        validate_file(origin, source, row["size_bytes"], row["sha256"], row["modified_at"])
        destination_within(target, source)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(origin), str(target))
        completed.append({"source": str(origin), "destination": str(target)})
        write_log()
        if number % 250 == 0 or number == len(moves):
            print(f"Moved {number:,} / {len(moves):,} files")
    # Remove only the folders these moves emptied, never the library itself.
    for folder in {origin.parent for origin, _, _ in moves}:
        while folder != source and folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
            folder = folder.parent
    print(f"Reorganized {len(completed):,} files. Undo log: {undo_root / 'undo_log.json'}")
    print("To put everything back, run scripts/undo_moves.py with this --source and the undo log as --log.")
    return len(completed), undo_root


def main() -> None:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--database", type=Path, default=project / "data" / "photo_catalogue.db")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        sort(args.source, args.database, args.apply)
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"Organisation stopped: {error}\n")


if __name__ == "__main__":
    main()
