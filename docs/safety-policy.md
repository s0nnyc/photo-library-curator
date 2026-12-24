# Safety policy

## Default behaviour

Every scan is read-only. The scanner stores metadata and hashes in its own catalogue database; it never changes the source files.

## No permanent deletion

Duplicate detection never deletes a source file. Exact-duplicate cleanup is
explicitly opt-in through `--apply`; it moves additional copies to a recoverable
sibling folder and records each move in an undo log. Visual similarity cleanup
requires browser approval or explicit opt-in automatic execution as described below.

## Review decisions

The legacy visual-review server stores group-level labels and notes in the
project's SQLite catalogue only. Those decisions cannot change a source file.
The newer AI-cleanup page performs a recoverable move only when the person
using the page submits an explicit cleanup approval.

Browser approvals must originate from the local review page, use JSON, and name
the exact displayed plan. The server binds the plan at startup and serializes
approvals; a different website or stale plan cannot submit an approval. Recovery
run directories cannot be reused by concurrent or repeated approvals.

## Cleanup plans

The cleanup-plan generator is report-only. It may recommend a keeper from a
confirmed **Keep one** group, but it cannot operate on files.

## AI-assisted cleanup

The normal workflow uses only high-confidence visual matches and exact content
duplicates. It automatically chooses the keeper with the highest resolution,
then largest file size. RAW files are left out of visual matching, because only
their small preview can be read. Before every browser-approved recovery move, it
validates the file size and hash and writes an undo log after every move.

All members of every affected group, including the keeper, are validated before
the first move. Missing keepers and same-size content changes stop the operation.
Exact-duplicate CLI cleanup uses the same validator and executor. It and the
organiser also check that the selected source matches the latest completed scan.
Source paths must resolve inside that library; symlink files and escaping
destinations are refused. Existing destinations are never intentionally replaced.

## Opt-in automatic cleanup

The `curate.py --auto` workflow previews the unified keeper policy without
opening the GUI or moving media. Execution requires both `--apply` and
`--accept-ai-risk`; incomplete combinations fail before analysis or moves.
The warning explicitly states that AI can group different photos and that
automatic mode skips per-photo review.

AI embeddings identify visual matches. Keeper selection is deterministic:
highest pixel dimensions, largest file size, then alphabetical relative path.
Exact byte copies use alphabetical relative path. This is not aesthetic ranking.
Automatic visual groups require every pair to meet the similarity threshold;
indirect/transitive-only groups are skipped for manual review. Older manifests
without eligibility information are also skipped. No automatic choice removes
an entire group, and no automatic operation permanently deletes files.

## Reversible organisation

Organisation starts with a dry run. `--apply` records each approved move with
original and destination paths in a sibling undo log. It never overwrites an
existing destination, including one that differs only in letter case.

`undo_moves.py` reads such a log and moves the files back. It starts with a dry
run, requires `--apply`, accepts only paths inside the library and its recovery
folder, and skips and reports a file whose original place is occupied.

The organiser validates size and scan modification time, or SHA-256 when the
scan contains hashes, before moves. An enriched catalogue with no GPS-tagged
photos can still sort into `No location` directories.

## Interrupted operations

Validation failures stop before the first move. The source library must remain
unchanged while an operation is running. Later OS/disk errors may leave a partial
run; the undo log is replaced atomically after each completed move and is
initialized before any move. This is not an all-or-nothing filesystem transaction
or a substitute for a backup. Review the log and rescan before another run.

## Active copy operations

The source library must be stable before a content-hash or metadata scan. We will not scan while an `rsync` operation is still writing to it.
