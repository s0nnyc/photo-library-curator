import json
import sqlite3
from pathlib import Path

import pytest
from PIL import Image

import scan_media
from enrich_locations import SCHEMA as LOCATION_SCHEMA
from scan_media import scan
from sort_library import album_folders, safe_name, sort, unique_destinations
from undo_moves import undo


def photo(path: Path, taken: str | None = None, changed: str | None = None, color=(1, 2, 3)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    exif = Image.Exif()
    if changed:
        exif[306] = changed
    if taken:
        exif.get_ifd(34665)[36867] = taken
    Image.new("RGB", (32, 24), color).save(path, exif=exif, format="TIFF" if path.suffix == ".DNG" else None)


def organise(library: Path, monkeypatch, *, duration: float = 2.5, places: dict[str, str] | None = None) -> tuple[set[str], Path]:
    monkeypatch.setattr(scan_media, "video_metadata", lambda path: (None, None, None, duration, None))
    database = library.parent / "catalogue.db"
    scan(library, database, library.parent / "report.md", hash_contents=False)
    with sqlite3.connect(database) as connection:
        connection.executescript(LOCATION_SCHEMA)
        scan_id = connection.execute("SELECT MAX(scan_id) FROM scan_runs").fetchone()[0]
        for path in library.rglob("*"):
            if path.name in (places or {}):
                connection.execute("INSERT INTO media_locations VALUES (?, ?, 0, 0, ?, 'SK', 0)", [scan_id, str(path.resolve()), places[path.name]])
    _, undo_root = sort(library, database, True)
    return files(library), undo_root


def files(library: Path) -> set[str]:
    return {path.relative_to(library).as_posix() for path in library.rglob("*") if path.is_file()}


def test_safe_name_removes_path_separators() -> None:
    assert safe_name("City/Name\\Country") == "City_Name_Country"


def test_collisions_ignore_letter_case_and_rename_related_files_together(tmp_path: Path) -> None:
    occupied: set[str] = set()
    first = unique_destinations(tmp_path, [tmp_path / "a" / "IMG_0001.JPG"], occupied)
    second = unique_destinations(tmp_path, [tmp_path / "b" / "img_0001.jpg", tmp_path / "b" / "img_0001.MOV"], occupied)
    assert [path.name for path in first] == ["IMG_0001.JPG"]
    assert [path.name for path in second] == ["img_0001__2.jpg", "img_0001__2.MOV"]


def test_file_already_at_its_destination_stays(tmp_path: Path) -> None:
    current = tmp_path / "IMG_0001.JPG"
    current.touch()
    assert unique_destinations(tmp_path, [current], set()) == [current]


@pytest.mark.parametrize(("path", "album"), [
    ("Wedding of Jana/a.jpg", ("Wedding of Jana",)),
    ("Italy/Rome/DCIM/100APPLE/a.jpg", ("Italy", "Rome")),
    ("2019/07/a.jpg", ()),
    ("Fotky/Dovolenka/a.jpg", ("Dovolenka",)),
    ("Trip (SK)/a.jpg", ("Trip - SK",)),
    ("Photos/2019/Bratislava (SK)/a.jpg", ()),
    ("Photos/2019/Italy/Rome/a.jpg", ("Italy", "Rome")),
    ("2019/Riga (LV)/a.jpg", ()),
    ("Unknown date/No location/a.jpg", ()),
    ("2019/Riga (LV)/Wedding/a.jpg", ("Wedding",)),
    ("Photos/2019/No location/Wedding/a.jpg", ("Wedding",)),
])
def test_album_folders(path: str, album: tuple[str, ...]) -> None:
    assert album_folders(Path(path)) == album


def test_sort_uses_taken_date_albums_and_places(tmp_path, monkeypatch) -> None:
    library = tmp_path / "library"
    photo(library / "DCIM/edited.jpg", "2019:07:14 10:00:00", "2024:02:01 09:00:00")
    photo(library / "DCIM/town.jpg", "2019:07:14 10:00:00")
    photo(library / "IMG-20230805-WA0012.jpg")
    photo(library / "Wedding of Jana/a.jpg", "2019:09:01 10:00:00")
    photo(library / "Wedding of Jana/undated.jpg")
    photo(library / "Mixed/a.jpg", "2018:09:01 10:00:00")
    photo(library / "Mixed/b.jpg", "2019:09:01 10:00:00")
    photo(library / "Mixed/undated.jpg")
    result, _ = organise(library, monkeypatch, places={"town.jpg": "Banská Štiavnica"})
    assert result == {
        "Photos/2019/No location/edited.jpg", "Photos/2019/Banská Štiavnica (SK)/town.jpg",
        "Photos/2023/No location/IMG-20230805-WA0012.jpg",
        "Photos/2019/Wedding of Jana/a.jpg", "Photos/2019/Wedding of Jana/undated.jpg",
        "Photos/2018/Mixed/a.jpg", "Photos/2019/Mixed/b.jpg", "Photos/Unknown date/Mixed/undated.jpg",
    }
    again, second_run = organise(library, monkeypatch, places={"town.jpg": "Banská Štiavnica"})
    assert again == result and not second_run.exists()


def test_related_files_stay_together_even_when_renamed(tmp_path, monkeypatch) -> None:
    library = tmp_path / "library"
    photo(library / "100APPLE/IMG_1.jpg", "2019:07:14 10:00:00")
    photo(library / "101APPLE/IMG_1.jpg", "2019:08:14 10:00:00", color=(9, 9, 9))
    photo(library / "101APPLE/IMG_1.DNG", "2019:08:14 10:00:00")
    for name in ("IMG_1.MOV", "IMG_1.AAE", "IMG_1.DNG.xmp", "lonely.AAE"):
        (library / "101APPLE" / name).write_text(name)
    result, _ = organise(library, monkeypatch)
    folder = "Photos/2019/No location/"
    assert result == {
        folder + "IMG_1.jpg", folder + "IMG_1__2.jpg", folder + "IMG_1__2.DNG", folder + "IMG_1__2.MOV",
        folder + "IMG_1__2.AAE", folder + "IMG_1__2.DNG.xmp", "Edits and sidecars/lonely.AAE",
    }
    assert organise(library, monkeypatch)[0] == result


def test_long_video_with_a_photo_name_is_not_a_live_photo(tmp_path, monkeypatch) -> None:
    library = tmp_path / "library"
    photo(library / "IMG_1.jpg", "2019:07:14 10:00:00")
    (library / "IMG_1.MOV").write_text("video")
    result, _ = organise(library, monkeypatch, duration=60)
    assert "Videos/Unknown date/No location/IMG_1.MOV" in result


def test_undo_restores_sort_and_can_be_repeated(tmp_path, monkeypatch) -> None:
    library = tmp_path / "library"
    photo(library / "Trip/a.jpg", "2019:07:14 10:00:00")
    photo(library / "b.jpg", "2020:07:14 10:00:00")
    before = files(library)
    after, undo_root = organise(library, monkeypatch)
    log = undo_root / "undo_log.json"
    assert undo(library, log, False) == (2, 0) and files(library) == after
    assert undo(library, log, True) == (2, 0) and files(library) == before
    assert not (library / "Photos").exists()
    assert undo(library, log, True) == (0, 0)


def test_undo_never_overwrites_and_reports_missing(tmp_path, monkeypatch) -> None:
    library = tmp_path / "library"
    for name in ("a.jpg", "b.jpg", "c.jpg"):
        photo(library / name, "2019:07:14 10:00:00")
    _, undo_root = organise(library, monkeypatch)
    (library / "a.jpg").write_text("new file")
    (library / "Photos/2019/No location/b.jpg").unlink()
    assert undo(library, undo_root / "undo_log.json", True) == (1, 2)
    assert (library / "a.jpg").read_text() == "new file"
    assert (library / "Photos/2019/No location/a.jpg").exists() and (library / "c.jpg").exists()


def test_undo_restores_cleanup_and_rejects_a_foreign_log(tmp_path) -> None:
    library, other = tmp_path / "library", tmp_path / "other"
    library.mkdir()
    other.mkdir()
    moved = tmp_path / "library-photo-curator-recovery" / "run" / "a.jpg"
    moved.parent.mkdir(parents=True)
    moved.write_text("photo")
    log = moved.parent / "undo_log.json"
    log.write_text(json.dumps({"moves": [{"source": str(library / "a.jpg"), "recovery_path": str(moved)}]}))
    with pytest.raises(ValueError, match="does not belong"):
        undo(other, log, True)
    assert undo(library, log, True) == (1, 0)
    assert (library / "a.jpg").read_text() == "photo"
