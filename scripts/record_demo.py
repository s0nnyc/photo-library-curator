"""Record the real demo UI using Playwright, applying only freshly created fixtures.

One-time browser install: uv tool run --from playwright playwright install chromium
Run: uv run --extra vision --with playwright python scripts/record_demo.py
"""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for_server(url: str, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Demo server stopped; inspect server logs in the workspace.")
        try:
            with urlopen(url, timeout=1):
                return
        except (URLError, TimeoutError):
            time.sleep(0.2)
    raise TimeoutError(f"Demo server did not start: {url}")


def record(workspace: Path, output: Path) -> None:
    from playwright.sync_api import sync_playwright, expect

    project = Path(__file__).resolve().parents[1]
    assets = project / "demo" / "assets"
    original_hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in assets.iterdir()}
    # Always create new disposable copies ourselves; never accept an existing manifest.
    workspace = workspace.resolve()
    subprocess.run([sys.executable, "-X", "faulthandler", str(project / "scripts/setup_demo.py"), "--output", str(workspace), "--ai", "--device", "cpu"], check=True, cwd=project)
    source = workspace / "library"
    before = {p.name: p.read_bytes() for p in source.iterdir()}
    manifest = json.loads((workspace / "cleanup_manifest.json").read_text())
    assert len(manifest["groups"]) == 2 and len(manifest["actions"]) == 2
    output.mkdir(parents=True, exist_ok=True)
    catalogue_port, review_port = free_port(), free_port()
    while catalogue_port == review_port:
        review_port = free_port()
    catalogue_url = f"http://127.0.0.1:{catalogue_port}"
    review_url = f"http://127.0.0.1:{review_port}"
    commands = [
        [sys.executable, "-u", "-X", "faulthandler", str(project / "scripts/catalog_server.py"), "--database", str(workspace / "catalogue.db"), "--port", str(catalogue_port)],
        [sys.executable, "-u", str(project / "scripts/cleanup_server.py"), "--manifest", str(workspace / "cleanup_manifest.json"), "--directory", str(workspace / "approval"), "--port", str(review_port)],
    ]
    processes = []
    logs = []
    try:
        for index, command in enumerate(commands):
            log = (workspace / f"server-{index}.log").open("w", encoding="utf-8")
            logs.append(log)
            processes.append(subprocess.Popen(command, stdout=log, stderr=log, cwd=project))
        for url, process in zip((catalogue_url, review_url), processes, strict=True):
            wait_for_server(url, process)
        # Warm the real model before recording, without changing or mocking responses.
        with urlopen(catalogue_url + "/api/semantic-search?q=a%20cup%20of%20coffee", timeout=180) as response:
            matches = json.load(response)["items"]
            assert all("coffee" in item["relative_path"] for item in matches[:2])
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1440, "height": 1000}, record_video_dir=str(workspace / "video"), record_video_size={"width": 1440, "height": 1000})
            page = context.new_page()
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(catalogue_url)
            expect(page.locator(".card")).to_have_count(5)
            expect(page.locator("#more")).to_be_hidden()
            page.wait_for_function("Array.from(document.images).every(image => image.complete && image.naturalWidth > 0)")
            page.screenshot(path=str(output / "01-catalogue.png"))
            page.wait_for_timeout(2500)
            page.locator("#search").press_sequentially("coffee", delay=100)
            page.locator("#apply").click()
            expect(page.locator(".card")).to_have_count(2)
            page.wait_for_timeout(2500)
            page.locator("#search").fill("")
            page.locator("#semantic").press_sequentially("a cup of coffee", delay=100)
            page.locator("#semantic-apply").click()
            expect(page.locator("#semantic-status")).to_contain_text("Top 5", timeout=60000)
            assert "coffee" in page.locator(".card code").first.inner_text()
            expect(page.locator("#more")).to_be_hidden()
            page.screenshot(path=str(output / "02-text-search.png"))
            page.wait_for_timeout(3500)
            page.locator("#semantic").fill("a cat")
            page.locator("#semantic-apply").click()
            expect(page.locator("#semantic-status")).to_contain_text('“a cat”', timeout=60000)
            assert "cat" in page.locator(".card code").first.inner_text()
            page.wait_for_timeout(2500)
            page.goto(review_url)
            expect(page.locator(".group")).to_have_count(2)
            page.wait_for_function("Array.from(document.images).every(image => image.complete && image.naturalWidth > 0)")
            page.locator("#review").click()
            page.screenshot(path=str(output / "03-review.png"), full_page=True)
            page.wait_for_timeout(3000)
            page.locator(".group").last.scroll_into_view_if_needed()
            page.wait_for_timeout(2000)
            page.locator("#review").scroll_into_view_if_needed()
            group = page.locator(".group").first
            group.locator(".keep-all").click()
            expect(page.locator("#summary")).to_contain_text("1 files")
            page.wait_for_timeout(2000)
            group.locator(".use-suggestion").click()
            expect(page.locator("#summary")).to_contain_text("2 files")
            page.wait_for_timeout(2000)
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#approve").click()
            expect(page.locator("#message")).to_contain_text("Moved 2 files", timeout=15000)
            expect(page.locator(".notice")).to_contain_text("Cleanup complete")
            page.screenshot(path=str(output / "04-approved.png"), full_page=True)
            page.wait_for_timeout(4000)
            video = page.video
            context.close()
            video.save_as(str(output / "walkthrough.webm"))
            browser.close()
            assert not errors, errors
        logs_found = list(workspace.glob("library-photo-curator-recovery/*/undo_log.json"))
        assert len(logs_found) == 1
        moves = json.loads(logs_found[0].read_text())["moves"]
        assert len(moves) == 2 and len(list(source.iterdir())) == 3
        for move in moves:
            assert Path(move["recovery_path"]).read_bytes() == before[Path(move["source"]).name]
        assert original_hashes == {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in assets.iterdir()}
        print(f"Verified real text search, both review groups, 2 recoverable moves, undo log, and untouched originals. Media: {output}")
    finally:
        for process in processes:
            if process.poll() is not None:
                print(f"Server exited before shutdown: {process.returncode}")
            else:
                process.terminate()
            process.wait(timeout=10)
        for log in logs:
            log.close()


def main() -> None:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=project / "data" / "demo-recording", help="Must not exist; fresh disposable fixtures will be created")
    parser.add_argument("--output", type=Path, default=project / "docs" / "media")
    args = parser.parse_args()
    record(args.workspace, args.output)


if __name__ == "__main__":
    main()
