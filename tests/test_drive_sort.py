import json

import pytest

import drive_sort
from drive_sort import ToolFailure, build_plan, list_drive


def node(name: str, *, folder: bool = False, taken: str | None = None, sha1: str | None = None, place=None, duration=None) -> dict:
    if folder:
        return {"uid": name, "type": "folder", "name": {"ok": True, "value": name}}
    metadata: dict = {}
    if taken:
        metadata["Camera"] = {"CaptureTime": taken, "Device": "Phone"}
    if place:
        metadata["Location"] = {"Latitude": place[0], "Longitude": place[1]}
    if duration is not None:
        metadata["Media"] = {"Duration": duration}
    return {
        "uid": "uid-" + name, "type": "file", "name": {"ok": True, "value": name},
        "activeRevision": {"claimedSize": 10, "claimedDigests": {"sha1": sha1 or name}, "claimedAdditionalMetadata": metadata or None},
    }


DRIVE = {
    "/my-files/pictures": [
        node("Wedding of Jana", folder=True), node("DCIM", folder=True),
        node("IMG-20230805-WA0012.jpg"), node("mystery.jpg"), node("notes.txt"),
        {"type": "file", "name": {"ok": False, "error": "cannot decrypt"}},
    ],
    "/my-files/pictures/Wedding of Jana": [
        node("a.jpg", taken="2019-09-01T10:00:00.000Z"), node("undated.jpg"),
    ],
    "/my-files/pictures/DCIM": [
        node("IMG_1.HEIC", taken="2021-12-31T23:30:00+01:00", place=(48.4586, 18.8931)),
        node("IMG_1.MOV", duration=2.5), node("IMG_1.AAE"),
        node("copy of a.jpg", taken="2019-09-01T10:00:00.000Z", sha1="a.jpg"),
    ],
}


def fake_tool(tool: str, arguments: list[str]) -> str:
    assert arguments[:3] == ["filesystem", "list", "--json"]
    return "Signed in.\n" + json.dumps(DRIVE[arguments[3]])


def test_plan_sorts_from_the_listing_alone() -> None:
    rows, unreadable = list_drive("proton-drive", "/my-files/pictures", fake_tool)
    next(row for row in rows if row["relative_path"] == "DCIM/IMG_1.HEIC").update(nearest_city="Banská Štiavnica", country_code="SK")
    plan = build_plan("/my-files/pictures", rows, unreadable)
    moves = {move["source"].removeprefix("/my-files/pictures/"): move["destination"].removeprefix("/my-files/pictures/") for move in plan["moves"]}
    assert moves == {
        "Wedding of Jana/a.jpg": "Photos/2019/Wedding of Jana/a.jpg",
        "Wedding of Jana/undated.jpg": "Photos/2019/Wedding of Jana/undated.jpg",
        "DCIM/IMG_1.HEIC": "Photos/2021/Banská Štiavnica (SK)/IMG_1.HEIC",
        "DCIM/IMG_1.MOV": "Photos/2021/Banská Štiavnica (SK)/IMG_1.MOV",
        "DCIM/IMG_1.AAE": "Photos/2021/Banská Štiavnica (SK)/IMG_1.AAE",
        "DCIM/copy of a.jpg": "Photos/2019/No location/copy of a.jpg",
        "IMG-20230805-WA0012.jpg": "Photos/2023/No location/IMG-20230805-WA0012.jpg",
        "mystery.jpg": "Photos/Unknown date/No location/mystery.jpg",
        "notes.txt": "Other files/notes.txt",
    }
    assert all(move["uid"] and move["sha1"] for move in plan["moves"])
    summary = plan["summary"]
    assert (summary["date_from_proton"], summary["date_from_file_name"], summary["no_date"]) == (3, 1, 3)
    assert (summary["exact_copies"], summary["unreadable_entries"], summary["files_to_move"]) == (1, 1, 9)
    assert plan["folders"]["Photos/2019/Wedding of Jana"] == 2


def test_a_sorted_drive_needs_no_moves_and_clashes_get_a_number() -> None:
    def row(path: str, taken: str | None) -> dict:
        return {
            "path": "/root/" + path, "relative_path": path, "media_kind": "image", "filename_group": "other",
            "size_bytes": 10, "sha1": path, "uid": path, "captured_at": taken, "date_source": "proton" if taken else None,
            "duration_seconds": None, "nearest_city": None, "country_code": None, "latitude": None, "longitude": None,
        }
    plan = build_plan("/root", [row("Photos/2019/No location/a.jpg", "2019-01-01T00:00:00"), row("inbox/A.JPG", "2019-02-01T00:00:00")])
    assert [(move["source"], move["destination"]) for move in plan["moves"]] == [("/root/inbox/A.JPG", "/root/Photos/2019/inbox/A.JPG")]
    plan = build_plan("/root", [row("Photos/2019/No location/a.jpg", "2019-01-01T00:00:00"), row("A.JPG", "2019-02-01T00:00:00")])
    assert [move["destination"] for move in plan["moves"]] == ["/root/Photos/2019/No location/A__2.JPG"]


def test_unreadable_listing_stops_with_a_plain_message() -> None:
    with pytest.raises(ValueError, match="could not be read"):
        list_drive("proton-drive", "/my-files", lambda tool, arguments: "Please sign in")


def test_a_drive_already_sorted_by_year_keeps_what_the_earlier_sort_knew() -> None:
    def row(path: str, taken: str | None = None, city: str | None = None) -> dict:
        return {
            "path": "/root/" + path, "relative_path": path, "media_kind": "image", "filename_group": "other",
            "size_bytes": 10, "sha1": path, "uid": path, "captured_at": taken, "date_source": "proton" if taken else None,
            "duration_seconds": None, "nearest_city": city, "country_code": "SK" if city else None, "latitude": None, "longitude": None,
        }
    plan = build_plan("/root", [
        row("2019/Riga (LV)/stays.jpg", "2019-05-01T10:00:00"),
        row("2019/Riga (LV)/no-gps-or-date-in-proton.jpg"),
        row("2015/No location/no-date-in-proton.jpg"),
        row("2015/No location/town-now-known.jpg", "2015-05-01T10:00:00", "Bratislava"),
        row("2024/No location/edited-later.jpg", "2019-07-14T10:00:00"),
        row("Unknown date/No location/IMG-20230805-WA0012.jpg", "2023-08-05T00:00:00"),
        row("Unknown date/No location/still-unknown.jpg"),
    ])
    assert plan["years_at_top"]
    assert {move["source"][6:]: move["destination"][6:] for move in plan["moves"]} == {
        "2015/No location/town-now-known.jpg": "2015/Bratislava (SK)/town-now-known.jpg",
        "2024/No location/edited-later.jpg": "2019/No location/edited-later.jpg",
        "Unknown date/No location/IMG-20230805-WA0012.jpg": "2023/No location/IMG-20230805-WA0012.jpg",
    }
    assert plan["routes"][0].keys() == {"from", "to", "files"}
    assert plan["summary"]["with_fingerprint"] == 7


def test_a_passing_failure_is_tried_again_and_a_lasting_one_stops(monkeypatch) -> None:
    waits: list[int] = []
    monkeypatch.setattr(drive_sort.time, "sleep", waits.append)
    calls = {"count": 0}

    def flaky(tool: str, arguments: list[str]) -> str:
        calls["count"] += 1
        if calls["count"] in {2, 3}:
            raise ToolFailure("proton-drive failed: too many requests")
        return fake_tool(tool, arguments)

    rows, _ = list_drive("proton-drive", "/my-files/pictures", flaky)
    assert len(rows) == 9 and waits == [10, 60]

    def broken(tool: str, arguments: list[str]) -> str:
        raise ToolFailure("proton-drive failed: offline")

    waits.clear()
    with pytest.raises(ToolFailure, match="offline"):
        list_drive("proton-drive", "/my-files/pictures", broken)
    assert waits == [10, 60, 180]


def test_the_error_shows_what_the_tool_said_not_its_frame(tmp_path, monkeypatch) -> None:
    class Done:
        returncode = 1
        stdout = ""
        stderr = "=====\nToo many requests\nPlease retry later\n=====\n"

    monkeypatch.setattr(drive_sort.shutil, "which", lambda tool: tool)
    monkeypatch.setattr(drive_sort.subprocess, "run", lambda *args, **kwargs: Done())
    with pytest.raises(ToolFailure, match="Too many requests . Please retry later"):
        drive_sort.run_tool("proton-drive", ["filesystem", "list"])
    Done.stderr = "Node not found: pictures"
    with pytest.raises(ValueError, match="capital letters") as stopped:
        drive_sort.run_tool("proton-drive", ["filesystem", "list"])
    assert not isinstance(stopped.value, ToolFailure)
