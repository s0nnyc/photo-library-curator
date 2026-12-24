# Photo Library Curator

A local-first tool for safely auditing, deduplicating, and organising a personal photo and video library. Your media stays on your computer: this project has no cloud account, upload, or telemetry.

It is designed for the very common problem of a large, unsorted collection copied from phones, cameras, and old drives.

**Try it without your own photos:** [five-image demo and presentation walkthrough](demo/README.md). [Watch the short walkthrough](docs/media/walkthrough.webm): text search → similar photos → approval → recoverable moves.

![Local AI text search on the bundled demo photos](docs/media/02-text-search.png)

## What it does

- inventories image, video, sidecar, and other files into a local SQLite catalogue
- finds byte-for-byte duplicates with SHA-256 hashes
- uses an optional local AI model on CPU or CUDA to search by description and suggest high-confidence visual duplicates
- reads capture dates and GPS coordinates, then assigns offline city labels
- organises files into a clear date, album, and location layout, and can put them back
- moves unwanted files only to a recoverable sibling folder, with an undo log

## Safety model

Analysis commands are read-only. CLI commands that move files require `--apply`; the browser cleanup page requires an explicit approval and confirmation.
Nothing is permanently deleted by this project: duplicate copies are moved to a recovery folder beside the source library, and every move is recorded in `undo_log.json`.

Exact cleanup and sorting reject a `--source` that does not match the latest completed scan in the selected database. Cleanup rechecks SHA-256 for every affected copy **and the keeper**, including same-size content changes, before the first move. Paths outside the source and existing recovery destinations are rejected. Automatic AI execution additionally requires `--auto --apply --accept-ai-risk`.

Back up your library and let any copy operation finish before scanning it. Start on a small test folder if you are unsure.

## Requirements

- [uv](https://docs.astral.sh/uv/) for reproducible Python environments
- Python 3.11 or newer (installed automatically by `uv` when needed)
- `ffprobe` from FFmpeg for video metadata (optional, but recommended)
- No GPU needed for inventory, exact duplicates, metadata, sorting, or catalogue browsing
- Optional AI: the `vision` dependency group, model weights, and CPU or a compatible NVIDIA/CUDA runtime

### Hardware and downloads

| Workflow | Compute | Practical starting point (guidance, not measured minimums) |
| --- | --- | --- |
| Inventory, SHA-256 duplicates, sorting, filename search | CPU; base dependencies only | 4 GB system RAM; space for the SQLite catalogue and reports |
| Local AI search and duplicate suggestions, small libraries | CPU; `vision` extra | 8 GB system RAM; start with `--batch-size 4`; substantially slower than GPU |
| Local AI on larger libraries | Compatible NVIDIA GPU, driver, CUDA-enabled PyTorch | Start with 4 GB VRAM and reduce batch size if memory runs out; 16 GB system RAM recommended |

The first AI run downloads the ViT-B-32 / `laion2b_s34b_b79k` model weights (roughly 600 MB). Allow several GB for the Python environment and model cache; CUDA builds can need more. Downloads require internet; cached inference stays local and no photo is uploaded. Models are cached in `.cache/huggingface` unless `HF_HOME` is set. `ffprobe` is optional for the image-only demo.

On Windows, model weights use the non-mapped `pread` reader to avoid a native crash observed with the memory-mapped safetensors loader. This also avoids creating a full-file bytes copy during loading; sufficient RAM for the model and checkpoint tensors is still required. It uses the supported [safetensors loading API](https://huggingface.co/docs/safetensors/en/api/torch#safetensorstorchload_file); weights and image preprocessing are unchanged.

Embedding uses CUDA when available and otherwise falls back to CPU. Force `--device cpu` or `--device cuda` with `embed_images.py` or `curate.py`. Installing `vision` alone does not guarantee a working CUDA runtime. Text search also works on CPU after embeddings exist.

Visual grouping currently compares every image with every other image in memory: one float32 score matrix alone takes about `4 × N²` bytes (about 400 MB for 10,000 images), plus masks, vectors, and Python data. Start with small folders; this is not yet a streaming large-library pipeline. Recovery folders retain the moved bytes, so cleanup does not free disk space by itself.

## Quick start: bundled demo, no GPU

Run from the repository root:

```bash
uv sync --python 3.11
uv run python scripts/setup_demo.py
uv run python scripts/catalog_server.py --database data/demo/catalogue.db
```

Open `http://127.0.0.1:8767` and search for `coffee` by filename. Five disposable images are created under `data/demo/library`; the bundled originals stay untouched. This path needs neither NumPy nor Torch. For description-based AI search and browser cleanup approval, follow the [full demo](demo/README.md).

On Ubuntu/Debian, install video support with:

```bash
sudo apt install ffmpeg
```

## Quick start: audit and exact duplicates

Clone the repository, enter it, and create the standard environment:

```bash
uv sync --python 3.11
```

Scan a library. Quoting the path makes spaces safe. `--hash` reads each file's contents so the scan can identify exact duplicates; it does not change any files.

```bash
uv run python scripts/scan_media.py --source "/path/to/photo-library" --hash
```

Preview the recoverable duplicate move first:

```bash
uv run python scripts/cleanup_exact_duplicates.py --source "/path/to/photo-library"
```

When the preview looks right, perform it:

```bash
uv run python scripts/cleanup_exact_duplicates.py --source "/path/to/photo-library" --apply
```

For example, a source at `/mnt/data/photos` creates recovery folders such as `/mnt/data/photos-photo-curator-recovery/exact-scan-…/`. Do not run the cleanup command twice against the same scan; scan again after the first move.

## Quick start: organise by date and location

The organiser sorts by the date a photo was taken. It reads the camera's "taken" date first, then a date in the file name (for example `IMG-20230805-WA0012.jpg`), and only then the file's last-changed date. Video dates come from the video file and are usually stored in UTC.

Folders you named yourself are kept as albums under the year. Folder names made by devices and apps (`DCIM`, `100APPLE`, `Camera`, `Downloads`, plain dates) are not albums. Photos outside an album are grouped by the nearest town, using only embedded GPS coordinates and the offline GeoNames `cities500` data. Files without a date or location still land in predictable folders.

A photo stays with the files that belong to it: its RAW original (`.dng`, `.nef`, `.cr2`, and similar), its Live Photo clip (a video of at most five seconds with the same name), and its edit files (`.aae`, `.xmp`). If one of them has to be renamed to avoid a clash, all of them are renamed the same way.

```bash
uv run python scripts/download_geodata.py
uv run python scripts/scan_media.py --source "/path/to/photo-library"
uv run python scripts/enrich_locations.py
uv run python scripts/sort_library.py --source "/path/to/photo-library"
```

The final command is a dry run. Add `--apply` only after checking it:

```bash
uv run python scripts/sort_library.py --source "/path/to/photo-library" --apply
```

The resulting layout is:

```text
photo-library/
├── Photos/2024/Bratislava (SK)/
├── Photos/2024/Wedding of Jana/
├── Videos/2024/No location/
├── Screenshots/
├── Edits and sidecars/
└── Other files/
```

An album whose dated files span several years is split across those years. Folders the sort leaves empty are removed. Each organisation run writes an undo log to a sibling `*-photo-curator-undo/` directory.

## Undo a sort or a cleanup

Every run that moves files prints the path of its `undo_log.json`. To put the files back, preview first, then add `--apply`:

```bash
uv run python scripts/undo_moves.py --source "/path/to/photo-library" --log "/path/to/undo_log.json"
uv run python scripts/undo_moves.py --source "/path/to/photo-library" --log "/path/to/undo_log.json" --apply
```

It works for sorting and for duplicate cleanup. It never overwrites: if another file now sits at the original place, that file is skipped and reported. Scan again afterwards.

## Plan a sort inside Proton Drive, without downloading

If the library lives in Proton Drive, the plan can be made from Proton's own listing. Proton stores the date taken, the GPS position, and a content fingerprint with each uploaded photo, so no photo is downloaded. This needs Proton's official [`proton-drive` command-line tool](https://proton.me/support/drive-cli), signed in once with `proton-drive auth login`. This project never signs in to Proton itself.

```bash
uv run python scripts/download_geodata.py
uv run python scripts/drive_sort.py plan --drive "/my-files/pictures"
```

The command only lists folders. It prints how many files have a date from Proton, from the file name, or none; how many are exact copies; and the folders the sort would create. The full list of moves is written to `data/drive_sort_plan.json`. It uses the same rules as sorting a folder on disk. A Drive folder that an earlier sort already filled, with year folders at its top, keeps that shape: only files whose year or town is now known better are planned to move, and a year or town the earlier sort worked out is kept when Proton stores none. **It changes nothing in Proton Drive**; carrying out the plan is not part of this command.

## Optional: local visual-duplicate review

This stage runs an OpenCLIP vision model locally. It prepares a local browser page where you can accept the recommended keeper, choose a different keeper, keep all, or remove a whole group to recovery.

```bash
uv sync --extra vision
uv run --extra vision python scripts/curate.py --source "/path/to/photo-library"
```

Open the local address printed in the terminal. Reopen an existing review without rescanning:

```bash
uv run --extra vision python scripts/curate.py --serve
```

## Optional: automatic cleanup without the GUI

This mode skips per-photo decisions only when explicitly chosen. **AI similarity can group different photographs.** The tool uses AI embeddings to identify matches; it does not judge which photo looks best. Its unified, deterministic keeper rule is highest pixel count, then largest file size, then alphabetical path. Byte-identical copies use alphabetical path because their contents are the same.

First analyze and preview without moving photos:

```bash
uv run --extra vision python scripts/curate.py --source "/path/to/photo-library" --auto --device cpu --batch-size 4
```

The terminal prints the warning, every selected keeper and recovery file, the total count/size, and any skipped groups. The recommendation is saved in `data/ai_cleanup_manifest.json`. To accept this exact saved recommendation without opening a browser:

```bash
uv run --extra vision python scripts/curate.py --auto --manifest data/ai_cleanup_manifest.json --apply --accept-ai-risk
```

`--auto` by itself is a dry run. `--apply` without both `--auto` and `--accept-ai-risk` is rejected by this workflow. A fresh analysis and execution can also be combined by adding those two execution flags to the first command; the warning is still printed before moves. The default workflow remains browser review.

Automatic cleanup includes only exact-copy groups and visual groups where **every pair** meets the configured threshold (default `0.998`). A chain of matches A↔B↔C does not qualify if A and C fail the threshold. Skipped groups remain available for manual review with `--serve`; older manifests without automatic eligibility must be regenerated. Hashes are required for all affected members. Missing/changed keepers, altered files, invalid paths, and recovery collisions abort validation before any move.

Selected copies move into a sibling recovery folder with an undo log. They are not permanently deleted and continue occupying disk space. Keep the library unchanged during execution. If an OS/disk error interrupts a move sequence, completed moves remain recorded; the operation is recoverable but is not an all-or-nothing filesystem transaction. Rescan before another cleanup.

## Useful commands

Run the automated checks:

```bash
uv run --extra dev pytest
```

Browse the latest local catalogue without moving anything:

```bash
uv run python scripts/catalog_server.py
```

Open `http://127.0.0.1:8767` in your browser.

Catalogue browsing and filename/year/type filters use the base installation. The **Find with local AI** button additionally requires `vision` and embeddings for the latest scan of the same database:

```bash
uv run --extra vision python scripts/embed_images.py --database data/photo_catalogue.db --device cpu --batch-size 4
uv run --extra vision python scripts/catalog_server.py --database data/photo_catalogue.db
```

For CUDA, use `--device cuda` with a compatible runtime. A new scan needs new embeddings. The catalogue displays an actionable message if AI packages or embeddings are missing; ordinary browsing remains usable.

## How it works

```text
media folder
    │
    ├─ scan metadata / optional SHA-256 hashes ──> local SQLite catalogue
    │                                                │
    ├─ offline GPS city lookup ──────────────────────┤
    ├─ optional local GPU embeddings ────────────────┤
    │                                                │
    └─ review or apply ──> organised folders / recovery folder + undo log
```

Project-generated catalogues, reports, thumbnails, model caches, and local environments are excluded from Git. Never commit a personal library, report thumbnails, SQLite catalogue, or recovery folder.

The explicitly redistributable fixtures in `demo/assets` and the presentation media in `docs/media` are deliberate exceptions; their sources are listed in [demo attribution](demo/ATTRIBUTION.md).

## Development

See [the contribution guide](CONTRIBUTING.md) and [the safety policy](docs/safety-policy.md). The project is released under the [MIT License](LICENSE).

GeoNames data is downloaded separately and remains subject to its [CC BY 4.0 attribution](https://download.geonames.org/export/dump/readme.txt).
