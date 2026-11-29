"""Serve a local cleanup approval page and execute only browser-approved moves."""

from __future__ import annotations

import argparse
import json
import threading
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from apply_cleanup import apply_actions
from build_ai_cleanup import actions_for_groups


def create_server(manifest_path: Path, directory: Path, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    plan = json.loads(manifest_path.read_text(encoding="utf-8"))
    approval_lock = threading.Lock()
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args: object, **kwargs: object) -> None:
            super().__init__(*args, directory=str(directory), **kwargs)

        def send_json(self, status: HTTPStatus, payload: object) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status); self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def do_POST(self) -> None:
            if self.path != "/api/approve-cleanup":
                self.send_json(HTTPStatus.NOT_FOUND, {"error": "Not found."}); return
            allowed_hosts = {f"{host}:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            request_host = self.headers.get("Host", "")
            if request_host not in allowed_hosts or self.headers.get("Origin") != f"http://{request_host}":
                self.send_json(HTTPStatus.FORBIDDEN, {"error": "Approval must come from this local review page."}); return
            if self.headers.get_content_type() != "application/json":
                self.send_json(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, {"error": "Approval requires JSON."}); return
            if not approval_lock.acquire(blocking=False):
                self.send_json(HTTPStatus.CONFLICT, {"error": "Another cleanup is already running."}); return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536: raise ValueError("Invalid request size.")
                payload = json.loads(self.rfile.read(size))
                if not isinstance(payload, dict) or payload.get("plan_id") != plan["plan_id"]:
                    raise ValueError("Approval does not match the displayed plan. Reopen the current review.")
                choices = payload.get("choices", {})
                if not isinstance(choices, dict) or not all(isinstance(key, str) and isinstance(value, str) for key, value in choices.items()):
                    raise ValueError("Invalid review choices.")
                actions = actions_for_groups(plan["groups"], choices)
                source = Path(plan["source_root"]).resolve(strict=True)
                recovery = source.parent / f"{source.name}-photo-curator-recovery"
                run_root = apply_actions(plan, actions, recovery, execute=True)
                status = HTTPStatus.OK
                result = {"moved": len(actions), "recovery_root": str(run_root)}
            except (ValueError, FileNotFoundError, OSError, json.JSONDecodeError) as error:
                status = HTTPStatus.BAD_REQUEST
                result = {"error": str(error)}
            finally:
                approval_lock.release()
            # Once a client receives a complete response, this operation is
            # finished. Do not retain the move lock while transmitting it.
            self.send_json(status, result)

    if not directory.joinpath("index.html").is_file():
        raise ValueError("Approval page is missing.")
    return ThreadingHTTPServer((host, port), Handler)


def serve(manifest_path: Path, directory: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    server = create_server(manifest_path, directory, host, port)
    print(f"Open http://{host}:{server.server_port} to approve or adjust the cleanup.")
    try: server.serve_forever()
    except KeyboardInterrupt: print("\nCleanup approval server stopped.")
    finally: server.server_close()


def main() -> None:
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=project / "data" / "ai_cleanup_manifest.json")
    parser.add_argument("--directory", type=Path, default=project / "reports" / "cleanup_approval")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    serve(args.manifest, args.directory, port=args.port)


if __name__ == "__main__": main()
