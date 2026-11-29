import json
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from apply_cleanup import apply_actions
from automatic_cleanup import automatic_cleanup
from build_ai_cleanup import actions_for_groups, build_recommendation, exact_duplicate_groups
from cleanup_exact_duplicates import cleanup
from cleanup_server import create_server
from enrich_locations import SCHEMA as LOCATION_SCHEMA
from scan_media import scan
from setup_demo import prepare_demo
from sort_library import sort

PROJECT = Path(__file__).resolve().parents[1]


@pytest.fixture
def demo(tmp_path):
    root = prepare_demo(tmp_path / "demo")
    with sqlite3.connect(root / "catalogue.db") as connection:
        groups = exact_duplicate_groups(connection, 1, set())
        cats = [dict(zip(("path", "relative_path", "size_bytes", "sha256", "width", "height"), row)) for row in connection.execute(
            "SELECT path, relative_path, size_bytes, sha256, width, height FROM media_files WHERE relative_path LIKE 'cat-%' ORDER BY relative_path"
        )]
    groups.insert(0, {"id": "visual-cats", "kind": "high-confidence visual match", "members": cats, "recommended_keeper": cats[0]["path"], "auto_eligible": True})
    plan = {"source_root": str(root / "library"), "plan_id": "safety-test", "groups": groups, "actions": actions_for_groups(groups)}
    return root, plan


def contents(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("operation", [cleanup, sort])
@pytest.mark.parametrize("execute", [False, True])
def test_wrong_source_rejected_before_any_moves(demo, tmp_path, operation, execute):
    root, _ = demo
    other = tmp_path / "wrong library"
    other.mkdir()
    before = contents(root / "library")
    with pytest.raises(ValueError, match="Source does not match"):
        operation(other, root / "catalogue.db", execute)
    assert contents(root / "library") == before
    assert list(other.iterdir()) == []


def test_exact_cleanup_rejects_unhashed_scan(demo):
    root, _ = demo
    scan(root / "library", root / "unhashed.db", root / "unhashed.md", hash_contents=False)
    with pytest.raises(ValueError, match="--hash"):
        cleanup(root / "library", root / "unhashed.db", True)
    assert len(list((root / "library").iterdir())) == 5


@pytest.mark.parametrize("changed_name", ["coffee-copy.jpg", "coffee-original.jpg"])
def test_exact_cleanup_rehashes_both_keeper_and_removal(demo, changed_name):
    root, _ = demo
    changed = root / "library" / changed_name
    data = changed.read_bytes()
    changed.write_bytes(bytes([data[0] ^ 1]) + data[1:])
    before = contents(root / "library")
    with pytest.raises(ValueError, match="content changed"):
        cleanup(root / "library", root / "catalogue.db", True)
    assert contents(root / "library") == before
    assert not (root / "library-photo-curator-recovery").exists()


def test_exact_cleanup_validates_and_logs_recoverable_move(demo):
    root, _ = demo
    before = contents(root / "library")
    cleanup(root / "library", root / "catalogue.db", False)
    assert contents(root / "library") == before
    cleanup(root / "library", root / "catalogue.db", True)
    logs = list(root.glob("library-photo-curator-recovery/*/undo_log.json"))
    moves = json.loads(logs[0].read_text())["moves"]
    assert len(moves) == 1
    for move in moves:
        assert Path(move["recovery_path"]).read_bytes() == before[Path(move["source"]).name]
    assert (root / "library" / "coffee-copy.jpg").exists()


def test_missing_keeper_stops_all_groups_before_first_move(demo):
    root, plan = demo
    Path(plan["groups"][-1]["recommended_keeper"]).unlink()
    before = contents(root / "library")
    with pytest.raises(FileNotFoundError):
        apply_actions(plan, plan["actions"], root / "recovery", True)
    assert contents(root / "library") == before
    assert not (root / "recovery").exists()


def test_changed_later_group_stops_all_groups_before_first_move(demo):
    root, plan = demo
    path = Path(plan["actions"][-1]["source_path"])
    path.write_bytes(b"x" * path.stat().st_size)
    before = contents(root / "library")
    with pytest.raises(ValueError, match="content changed"):
        apply_actions(plan, plan["actions"], root / "recovery", True)
    assert contents(root / "library") == before
    assert not (root / "recovery").exists()


def test_recovery_collision_preserves_source_and_destination(demo):
    root, plan = demo
    collision = root / "recovery" / plan["plan_id"] / plan["actions"][-1]["relative_path"]
    collision.parent.mkdir(parents=True)
    collision.write_bytes(b"already here")
    before = contents(root / "library")
    with pytest.raises(FileExistsError):
        apply_actions(plan, plan["actions"], root / "recovery", True)
    assert contents(root / "library") == before
    assert collision.read_bytes() == b"already here"


@pytest.mark.parametrize("plan_id", ["../escape", "..\\escape", "/absolute", ".", ".."])
def test_recovery_plan_id_cannot_escape_its_folder(demo, plan_id):
    root, plan = demo
    plan["plan_id"] = plan_id
    with pytest.raises(ValueError, match="plan ID"):
        apply_actions(plan, plan["actions"], root / "recovery", True)
    assert len(list((root / "library").iterdir())) == 5


def test_recovery_cannot_be_inside_library(demo):
    root, plan = demo
    with pytest.raises(ValueError, match="outside the source"):
        apply_actions(plan, plan["actions"], root / "library" / "recovery", True)


def test_interrupted_move_preserves_log_of_completed_moves(demo, monkeypatch):
    root, plan = demo
    import apply_cleanup
    original_move = apply_cleanup.shutil.move
    calls = 0

    def fail_on_second_move(*args):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated disk failure")
        return original_move(*args)

    monkeypatch.setattr(apply_cleanup.shutil, "move", fail_on_second_move)
    with pytest.raises(OSError, match="disk failure"):
        apply_actions(plan, plan["actions"], root / "recovery", True)
    moves = json.loads((root / "recovery" / plan["plan_id"] / "undo_log.json").read_text())["moves"]
    assert len(moves) == 1 and Path(moves[0]["recovery_path"]).exists()
    assert not Path(moves[0]["source"]).exists()
    assert len(list((root / "library").iterdir())) == 4


def test_outside_source_in_catalogue_is_rejected(demo, tmp_path):
    root, _ = demo
    outsider = tmp_path / "outside.jpg"
    outsider.write_bytes((root / "library" / "coffee-original.jpg").read_bytes())
    with sqlite3.connect(root / "catalogue.db") as connection:
        connection.execute("UPDATE media_files SET path = ? WHERE relative_path = 'coffee-original.jpg'", [str(outsider)])
    with pytest.raises(ValueError, match="outside the source"):
        cleanup(root / "library", root / "catalogue.db", True)
    assert outsider.exists() and len(list((root / "library").iterdir())) == 5


def test_sort_allows_no_gps_and_logs_every_move(demo):
    root, _ = demo
    with sqlite3.connect(root / "catalogue.db") as connection:
        connection.executescript(LOCATION_SCHEMA)
    before = contents(root / "library")
    count, preview = sort(root / "library", root / "catalogue.db", False)
    assert count == 5 and not preview.exists()
    assert contents(root / "library") == before
    count, undo = sort(root / "library", root / "catalogue.db", True)
    moves = json.loads((undo / "undo_log.json").read_text())["moves"]
    assert count == len(moves) == 5
    for move in moves:
        assert Path(move["destination"]).read_bytes() == before[Path(move["source"]).name]
    assert (root / "library" / "Photos" / "2024" / "No location" / "cat-original.png").exists()


def test_sort_rejects_changed_file_before_first_move(demo):
    root, _ = demo
    with sqlite3.connect(root / "catalogue.db") as connection:
        connection.executescript(LOCATION_SCHEMA)
    path = root / "library" / "rocket.jpg"
    path.write_bytes(b"x" * path.stat().st_size)
    before = contents(root / "library")
    with pytest.raises(ValueError, match="content changed"):
        sort(root / "library", root / "catalogue.db", True)
    assert contents(root / "library") == before


def test_automatic_mode_previews_then_applies_without_gui(demo, capsys):
    root, plan = demo
    before = contents(root / "library")
    recovery = automatic_cleanup(plan)
    assert not recovery.exists() and contents(root / "library") == before
    assert "WARNING" in capsys.readouterr().out
    with pytest.raises(ValueError, match="--accept-ai-risk"):
        automatic_cleanup(plan, execute=True)
    assert contents(root / "library") == before
    recovery = automatic_cleanup(plan, execute=True, accept_ai_risk=True)
    moves = json.loads((recovery / "undo_log.json").read_text())["moves"]
    assert len(moves) == 2 and len(list((root / "library").iterdir())) == 3
    for group in plan["groups"]:
        assert Path(group["recommended_keeper"]).exists()
    for move in moves:
        assert Path(move["recovery_path"]).read_bytes() == before[Path(move["source"]).name]


def test_auto_skips_indirect_visual_matches_but_preserves_manual_review(demo, monkeypatch):
    root, _ = demo
    import build_ai_cleanup
    with sqlite3.connect(root / "catalogue.db") as connection:
        columns = ("path", "relative_path", "size_bytes", "sha256", "width", "height")
        items = [dict(zip(columns, row)) for row in connection.execute(
            "SELECT path, relative_path, size_bytes, sha256, width, height FROM media_files WHERE relative_path NOT LIKE 'coffee%' ORDER BY relative_path"
        )]
    # Synthetic graph tests grouping only; real CLIP is verified separately in the demo.
    monkeypatch.setattr(build_ai_cleanup, "candidates", lambda *_: (1, "graph-fixture", items, [(0, 1, 0.999), (1, 2, 0.999)]))
    plan = build_recommendation(root / "catalogue.db", root / "plan.json", root / "plan.md")
    visual = next(group for group in plan["groups"] if group["kind"] == "high-confidence visual match")
    assert len(visual["members"]) == 3 and not visual["auto_eligible"]
    recovery = automatic_cleanup(plan, execute=True, accept_ai_risk=True)
    assert len(json.loads((recovery / "undo_log.json").read_text())["moves"]) == 1
    assert all(Path(member["path"]).exists() for member in visual["members"])


@pytest.mark.parametrize("flags", [["--apply"], ["--auto", "--apply"], ["--accept-ai-risk"], ["--auto", "--accept-ai-risk"], ["--auto", "--serve"]])
def test_cli_rejects_incomplete_consent_before_touching_library(demo, flags):
    root, plan = demo
    manifest = root / "plan.json"
    manifest.write_text(json.dumps(plan))
    result = subprocess.run([sys.executable, "scripts/curate.py", "--manifest", str(manifest), *flags], cwd=PROJECT, capture_output=True, text=True)
    assert result.returncode == 2
    assert len(list((root / "library").iterdir())) == 5


def test_cli_auto_needs_no_gui_or_torch_when_plan_already_exists(demo):
    root, plan = demo
    manifest = root / "plan.json"
    manifest.write_text(json.dumps(plan))
    command = [sys.executable, "scripts/curate.py", "--auto", "--manifest", str(manifest)]
    preview = subprocess.run(command, cwd=PROJECT, capture_output=True, text=True, timeout=30)
    assert preview.returncode == 0, preview.stderr
    assert "Dry run: 2 files" in preview.stdout and "WARNING" in preview.stdout
    assert len(list((root / "library").iterdir())) == 5
    applied = subprocess.run(command + ["--apply", "--accept-ai-risk"], cwd=PROJECT, capture_output=True, text=True, timeout=30)
    assert applied.returncode == 0, applied.stderr
    assert "Moved 2 files" in applied.stdout
    repeated = subprocess.run(command + ["--apply", "--accept-ai-risk"], cwd=PROJECT, capture_output=True, text=True, timeout=30)
    assert repeated.returncode != 0
    assert len(list((root / "library").iterdir())) == 3


def test_every_python_source_compiles_on_supported_runtime():
    for folder in ("scripts", "src", "tests"):
        for path in (PROJECT / folder).rglob("*.py"):
            compile(path.read_text(encoding="utf-8"), str(path), "exec")


def test_browser_approval_requires_local_origin_and_exact_plan(demo, monkeypatch):
    root, plan = demo
    manifest = root / "plan.json"
    manifest.write_text(json.dumps(plan))
    page = root / "page"
    page.mkdir()
    (page / "index.html").write_text("Review")
    server = create_server(manifest, page, port=0)
    resume_response = threading.Event()
    send_json = server.RequestHandlerClass.send_json

    def pause_after_stale_response(handler, status, payload):
        send_json(handler, status, payload)
        if status == 400 and payload.get("error", "").startswith("Approval does not match"):
            # Reproduce a slow handler after its client has received a complete
            # response. A subsequent request must not see a stale cleanup lock.
            resume_response.wait(timeout=5)

    monkeypatch.setattr(server.RequestHandlerClass, "send_json", pause_after_stale_response)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    origin = f"http://127.0.0.1:{server.server_port}"

    def post(payload, request_origin, content_type="application/json"):
        request = Request(origin + "/api/approve-cleanup", data=json.dumps(payload).encode(), headers={"Origin": request_origin, "Content-Type": content_type}, method="POST")
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            return error.code, json.load(error)

    try:
        payload = {"plan_id": plan["plan_id"], "choices": {}}
        assert post(payload, "https://unrelated.example")[0] == 403
        assert post(payload, origin, "text/plain")[0] == 415
        assert post({"plan_id": "stale", "choices": {}}, origin)[0] == 400
        assert post({"plan_id": plan["plan_id"], "choices": {"unknown": "keep_all"}}, origin)[0] == 400
        resume_response.set()
        assert len(list((root / "library").iterdir())) == 5
        status, result = post(payload, origin)
        assert status == 200 and result["moved"] == 2
        assert len(list((root / "library").iterdir())) == 3
        assert post(payload, origin)[0] == 400
    finally:
        resume_response.set()
        server.shutdown()
        worker.join(timeout=5)
        server.server_close()
