"""Apply review decisions. Staged alias writeback, explicit commit required.

Two steps on purpose. Approving a match records a decision; it does not touch
item_aliases. A separate commit promotes staged aliases into the master table.

The reason is that item_aliases is the asset that compounds across every
engagement. A careless bulk approval that wrote straight through would poison
it permanently, and unlike a bad report there would be no way to tell which
entries were wrong later.

Decisions append and never overwrite (invariant #4). When a distributor
challenges a number six months on, the record shows who decided what and when.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from ..core import ids, schemas, storage

STAGED_FILENAME = "staged_aliases.json"


def record_decision(
    match_id: str,
    decision: str,
    reviewer: str,
    engagement: str,
    note: str = "",
) -> dict[str, str]:
    """Append one human decision to the audit trail."""
    if decision not in (
        schemas.DECISION_APPROVE,
        schemas.DECISION_REJECT,
        schemas.DECISION_NEW_ITEM,
        schemas.DECISION_SKIP,
    ):
        raise ValueError(f"unknown decision {decision!r}")

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    row = {
        "decision_id": ids.make_id("decision", match_id, reviewer, now),
        "match_id": match_id,
        "decision": decision,
        "reviewer": reviewer,
        "decided_at": now,
        "note": note,
    }
    storage.append_row("review_decisions", row, engagement)
    return row


def latest_decisions(engagement: str) -> dict[str, dict[str, str]]:
    """Most recent decision per match. Later rows supersede earlier ones,
    while both stay on the record."""
    out: dict[str, dict[str, str]] = {}
    for row in storage.read_table("review_decisions", engagement):
        out[row["match_id"]] = row
    return out


def apply_decisions(engagement: str) -> dict[str, int]:
    """Fold recorded decisions into match statuses.

    Idempotent: running twice produces the same table. Skips leave a match
    pending so it reappears in the queue.
    """
    decisions = latest_decisions(engagement)
    matches = storage.read_table("matches", engagement)
    counts = {"approved": 0, "rejected": 0, "new_item": 0, "untouched": 0}

    for m in matches:
        d = decisions.get(m.get("match_id", ""))
        if d is None:
            counts["untouched"] += 1
            continue
        verdict = d["decision"]
        if verdict == schemas.DECISION_APPROVE:
            m["status"] = schemas.MATCH_APPROVED
            counts["approved"] += 1
        elif verdict == schemas.DECISION_REJECT:
            m["status"] = schemas.MATCH_REJECTED
            counts["rejected"] += 1
        elif verdict == schemas.DECISION_NEW_ITEM:
            m["status"] = schemas.MATCH_UNMATCHED
            counts["new_item"] += 1
        else:
            counts["untouched"] += 1

    storage.write_table("matches", matches, engagement)
    return counts


def stage_aliases(engagement: str, source_org: str, reviewer: str) -> Path:
    """Collect aliases implied by approved matches, WITHOUT writing master.

    Produces a file for inspection. Nothing reaches item_aliases until
    commit_aliases runs.
    """
    approved = {
        m["inv_line_id"]: m
        for m in storage.read_table("matches", engagement)
        if m.get("status") == schemas.MATCH_APPROVED and m.get("canonical_id")
    }
    inv_lines = {r["inv_line_id"]: r for r in storage.read_table("invoice_lines", engagement)}
    existing = {
        (r["source_org"].upper(), r["raw_code"].upper())
        for r in storage.read_table("item_aliases")
    }

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    staged: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for inv_line_id, match in approved.items():
        line = inv_lines.get(inv_line_id)
        if line is None:
            continue
        code = (line.get("raw_code") or "").strip()
        if not code:
            continue
        key = (source_org.upper(), code.upper())
        if key in existing or key in seen:
            continue
        seen.add(key)
        staged.append(
            {
                "alias_id": ids.alias_id(source_org, code, line.get("pack_string", "")),
                "canonical_id": match["canonical_id"],
                "source_org": source_org,
                "raw_code": code,
                "raw_description": line.get("raw_description", ""),
                "pack_string": line.get("pack_string", ""),
                "confidence": match.get("confidence", ""),
                "created_by": reviewer,
                "created_at": now,
                "engagement_id": engagement,
            }
        )

    path = _staged_path(engagement)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(staged, indent=2), encoding="utf-8")
    return path


def commit_aliases(engagement: str, confirm: bool = False) -> int:
    """Promote staged aliases into the master table.

    confirm must be passed explicitly. The awkwardness is deliberate: this is
    the one operation in the pipeline that cannot be cleanly undone.
    """
    if not confirm:
        raise PermissionError(
            "commit_aliases writes to the master item graph and is not reversible. "
            "Review the staged file, then call again with confirm=True."
        )
    path = _staged_path(engagement)
    if not path.exists():
        return 0
    staged = json.loads(path.read_text(encoding="utf-8"))
    if not staged:
        return 0
    storage.upsert_rows("item_aliases", staged, key="alias_id")
    return len(staged)


def _staged_path(engagement: str) -> Path:
    return storage._root() / "data" / "staging" / engagement / STAGED_FILENAME
