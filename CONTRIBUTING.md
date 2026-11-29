# Contributing

Thank you for helping make local photo-library management safer and easier.

## Local setup

```bash
uv sync --extra dev
uv run python -m compileall -q scripts src tests
uv run --extra dev pytest
```

Use a small, disposable test library. Do not add personal photos, videos, generated thumbnails, SQLite catalogues, model caches, or recovery folders to a commit.

The redistributable fixtures in `demo/assets` and screenshots/video in `docs/media` are intentional exceptions, with sources in `demo/ATTRIBUTION.md`. Use `scripts/setup_demo.py` to create working copies under ignored `data/`; never run cleanup against the tracked fixtures. See `demo/README.md` for base and optional AI workflows. CI exercises the base demo on Linux and Windows without Torch; AI checks run locally with `uv run --extra dev --extra vision pytest`.

## Safety requirements

- Scans and recommendations must be read-only.
- Any filesystem change must be opt-in, clearly described, and use `--apply`.
- Moves must be recoverable and logged with original and destination paths.
- Never silently overwrite a source file.
- Tests must cover file-selection and path-handling logic before an operation can move media.
- Test same-size changes to both removals and keepers, mismatched source/database, interrupted moves, path escapes, and recovery collisions.
- Automatic execution must remain opt-in, warn about AI mistakes, retain a keeper, and skip groups that match only transitively.

## Pull requests

Keep each change focused. Explain how you tested it and call out any behaviour that can change a user's files or disk usage.
