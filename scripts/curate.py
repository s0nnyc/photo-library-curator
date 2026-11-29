"""Run the simple Photo Library Curator workflow."""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path

from build_ai_cleanup import DEFAULT_THRESHOLD, build_recommendation
from build_cleanup_page import build_page
from cleanup_server import serve
from automatic_cleanup import automatic_cleanup
from scan_media import scan


def main(argv: list[str] | None = None) -> None:
    project_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Photo library to analyze (read-only during analysis)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve", action="store_true", help="Open the current recommendation without rescanning")
    mode.add_argument("--auto", action="store_true", help="Skip the GUI and preview the unified keeper policy; use --apply --accept-ai-risk to execute")
    parser.add_argument("--apply", action="store_true", help="Execute automatic recovery moves (requires --auto --accept-ai-risk)")
    parser.add_argument("--accept-ai-risk", action="store_true", help="Acknowledge that AI can group different photos and skip per-photo review")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--device", choices=("auto", "cpu", "cuda"), default="auto")
    parser.add_argument("--database", type=Path, default=project_root / "data" / "photo_catalogue.db")
    parser.add_argument("--manifest", type=Path, default=project_root / "data" / "ai_cleanup_manifest.json")
    parser.add_argument("--report-dir", type=Path, default=project_root / "reports")
    args = parser.parse_args(argv)
    if not 0 < args.threshold <= 1:
        parser.error("--threshold must be greater than 0 and at most 1")
    if args.batch_size < 1:
        parser.error("--batch-size must be positive")
    if args.apply and not (args.auto and args.accept_ai_risk):
        parser.error("--apply requires --auto and --accept-ai-risk. AI can group different photos; other copies move to recovery.")
    if args.accept_ai_risk and not (args.auto and args.apply):
        parser.error("--accept-ai-risk is only used with --auto --apply")
    if args.serve and args.source:
        parser.error("Use --source to analyze or --serve to reopen, not both")
    if not args.source and not (args.serve or args.auto):
        parser.error("--source is required when analyzing a library. Use --serve to reopen an existing recommendation.")
    try:
        if args.source:
            from embed_images import embed
            scan(args.source, args.database, args.report_dir / "inventory.md", hash_contents=True)
            embed(args.database, args.batch_size, limit=None, device_name=args.device)
            build_recommendation(args.database, args.manifest, args.report_dir / "cleanup_recommendation.md", args.threshold)
        if args.auto:
            plan = json.loads(args.manifest.read_text(encoding="utf-8"))
            automatic_cleanup(plan, execute=args.apply, accept_ai_risk=args.accept_ai_risk)
            return
        page = args.report_dir / "cleanup_approval"
        build_page(args.manifest, page)
        serve(args.manifest, page)
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(1, f"Workflow stopped: {error}\n")


if __name__ == "__main__":
    main()
