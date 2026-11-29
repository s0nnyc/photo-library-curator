# Try the bundled demo

Run all commands from the repository root. No personal photos, cloud account, or API key are needed. Source images and their terms are in [ATTRIBUTION.md](ATTRIBUTION.md). Generated libraries, databases, and recovery folders stay under ignored `data/`.

## Base demo: catalogue and exact duplicates

```bash
uv sync --python 3.11
uv run python scripts/setup_demo.py
uv run python scripts/catalog_server.py --database data/demo/catalogue.db
```

Open <http://127.0.0.1:8767>. There are five photos: two cats, two coffees, and a rocket. Search `coffee` in the filename field: two results. The year filter can select the synthetic 2024 cat dates or 2025 coffee dates; the rocket has no embedded capture date. Stop the server with Ctrl+C.

Preview the one exact duplicate without moving it:

```bash
uv run python scripts/cleanup_exact_duplicates.py --source data/demo/library --database data/demo/catalogue.db
```

Expected: **1 exact duplicate copy**. The cat PNGs have identical pixels but different text metadata and hashes, so SHA-256 alone does not group them. There are no synthetic embeddings or canned search responses.

## Full demo: local AI and approval

This uses a separate fresh output so it can follow the base demo. The initial model download needs internet; subsequent runs can use the local cache. CPU is supported and may take a little time. See [hardware guidance](../README.md#hardware-and-downloads).

```bash
uv sync --python 3.11 --extra vision
uv run --extra vision python scripts/setup_demo.py --output data/demo-ai --ai --device cpu
```

Start the catalogue and approval server in **two terminals**:

```bash
uv run --extra vision python scripts/catalog_server.py --database data/demo-ai/catalogue.db
```

```bash
uv run --extra vision python scripts/cleanup_server.py --manifest data/demo-ai/cleanup_manifest.json --directory data/demo-ai/approval
```

1. At <http://127.0.0.1:8767>, enter `a cup of coffee` in **Describe a photo** and click **Find with local AI**. The two coffees should rank first. AI scores rank similarity; they are not probabilities. Search `a cat` to bring the cats to the top.
2. At <http://127.0.0.1:8765>, inspect **two groups**: a high-confidence visual match for the cat exports, and an exact duplicate coffee group. The default threshold remains `0.998`; the visual fixture is deliberately the same pixels with changed metadata, not a benchmark for real burst photography.
3. Click **Review / change suggestion**. Choose a keeper by clicking a photo, or try **Keep all**. **Use suggested keeper** restores the default.
4. Click **Approve adjusted cleanup**, then confirm the browser dialog. With both suggested keepers selected, **two files move to recovery**, three remain in the demo library, and `undo_log.json` lists both source and recovery paths. No file is permanently deleted. The recovery folder is `data/demo-ai/library-photo-curator-recovery/scan-…/`.

The catalogue is a snapshot: rescan after moves if you want current file counts. Do not approve the same manifest twice. To repeat the demo, choose another unused output, for example `--output data/demo-take-2`. Setup refuses to overwrite an existing workspace, including its recovery log. The tracked originals in `demo/assets` are unchanged.

## Alternative: no-GUI automatic demo

Use fresh copies so it works independently of any earlier browser approval:

```bash
uv run --extra vision python scripts/setup_demo.py --output data/demo-auto --ai --device cpu
uv run --extra vision python scripts/curate.py --auto --manifest data/demo-auto/cleanup_manifest.json
```

Expected: a visible AI-risk warning, two keepers, and two files proposed for recovery. The dry run keeps all five files. To explicitly choose automatic execution:

```bash
uv run --extra vision python scripts/curate.py --auto --manifest data/demo-auto/cleanup_manifest.json --apply --accept-ai-risk
```

Expected: **two moves**, **three remaining files**, and an undo log below `data/demo-auto/library-photo-curator-recovery/`. Both chosen keepers remain present. There is no browser, group clicking, or permanent deletion. The recorded warning explains that visual similarity is fallible and the keeper rule uses resolution, size, and alphabetical path rather than aesthetic judgment. See [the full automatic-mode rules](../README.md#optional-automatic-cleanup-without-the-gui).

## Presentation assets

[Watch the recorded walkthrough](../docs/media/walkthrough.webm) (no audio). It shows real local AI results and an approved recoverable move on disposable demo copies.

| Step | Screenshot |
| --- | --- |
| Catalogue before changes | [01-catalogue.png](../docs/media/01-catalogue.png) |
| Search by description | [02-text-search.png](../docs/media/02-text-search.png) |
| Similar photos and keeper review | [03-review.png](../docs/media/03-review.png) |
| Approved cleanup and undo log confirmation | [04-approved.png](../docs/media/04-approved.png) |

Suggested 60-second narration: “All photos stay local. I can find coffee by describing it, even without relying on the filename. The review distinguishes exact copies from identical-looking exports. I choose what stays, approve the move, and can recover every moved file using the undo log.”

To regenerate the media after UI changes, see [the recording script](../scripts/record_demo.py). It creates its own fresh disposable AI demo, starts and stops the servers, checks the real results, and verifies recovered bytes and untouched bundled originals. Its optional Playwright dependency is separate from the application and CI:

```bash
uv tool run --from playwright playwright install chromium
uv run --extra vision --with playwright python scripts/record_demo.py
```

It writes `docs/media` and uses a new `data/demo-recording` workspace. For another take, pass a fresh `--workspace data/demo-recording-2`.
