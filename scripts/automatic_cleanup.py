"""Preview or explicitly apply the unified keeper policy without per-group review."""

from __future__ import annotations

from pathlib import Path

from apply_cleanup import apply_actions
from build_ai_cleanup import actions_for_groups

RISK_NOTICE = (
    "WARNING: AI visual similarity can group different photos. Automatic mode skips per-photo review. "
    "It keeps the highest-resolution image, then largest file, then alphabetical path; "
    "exact copies use alphabetical path. This is a deterministic keeper rule, not an aesthetic quality judgment. "
    "Other copies move to recovery with an undo log; nothing is permanently deleted. "
    "Keep the library unchanged during execution."
)


def automatic_cleanup(plan: dict, *, execute: bool = False, accept_ai_risk: bool = False) -> Path:
    print(RISK_NOTICE, flush=True)
    if execute and not accept_ai_risk:
        raise ValueError("Automatic execution requires --apply and --accept-ai-risk after reading the warning.")
    eligible = []
    for group in plan["groups"]:
        if group.get("auto_eligible") is not True:
            print(f"SKIP {group['id']}: {group.get('auto_skip_reason') or 'No automatic eligibility recorded; regenerate the recommendation.'}")
            continue
        if len(group["members"]) < 2 or not all(member.get("sha256") for member in group["members"]):
            raise ValueError("Automatic cleanup requires hashed groups with at least two members. Rescan with --hash.")
        eligible.append(group)
        keeper = next((member for member in group["members"] if member["path"] == group["recommended_keeper"]), None)
        if keeper is None:
            raise ValueError("The recommended keeper is not a member of its group.")
        print(f"KEEP {keeper['relative_path']} ({group['kind']})")
    actions = actions_for_groups(eligible)
    for action in actions:
        print(f"RECOVER {action['relative_path']}")
    print(f"Automatic plan: {len(eligible)} groups, {len(actions)} files, {sum(action['expected_size_bytes'] for action in actions) / 1024**2:.1f} MiB to recovery.")
    source = Path(plan["source_root"]).resolve(strict=True)
    recovery = source.parent / f"{source.name}-photo-curator-recovery"
    run = apply_actions(plan, actions, recovery, execute=execute)
    if not execute:
        print("To execute this saved automatic plan, use --auto --apply --accept-ai-risk.")
    return run
