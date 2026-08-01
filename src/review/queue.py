"""Build the review queue JSON from low-confidence matches.

The emitted shape is fixed by ARCHITECTURE.md and is the contract the UI is
designed against. Adding a field here means changing that document first.

Ordering is by dollar impact, descending. Most of the recoverable money sits
in a small fraction of lines, so reviewing top-down means the queue can be
stopped at any point and the work already done is the work that mattered.
Reconciling every line is engineering vanity.
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from ..core import schemas
from ..stages import normalize, reconcile


def build(
    matches: Sequence[dict[str, str]],
    invoice_lines: Sequence[dict[str, str]],
    contract_lines: Sequence[dict[str, str]],
    decided_match_ids: frozenset[str] = frozenset(),
) -> list[dict]:
    """Assemble queue items for every match still awaiting a human call."""
    inv_by_id = {r["inv_line_id"]: r for r in invoice_lines}
    cl_by_id = {r["line_id"]: r for r in contract_lines}

    grouped: dict[str, list[dict[str, str]]] = {}
    for m in matches:
        if m.get("status") != schemas.MATCH_PENDING:
            continue
        if m.get("match_id") in decided_match_ids:
            continue
        grouped.setdefault(m["inv_line_id"], []).append(m)

    items: list[dict] = []
    for inv_line_id, group in grouped.items():
        inv = inv_by_id.get(inv_line_id)
        if inv is None:
            continue
        group.sort(key=lambda m: float(m.get("confidence") or 0), reverse=True)
        items.append(_item(inv, group, cl_by_id))

    items.sort(key=lambda i: i["_sort_impact"], reverse=True)
    for item in items:
        del item["_sort_impact"]
    return items


def _item(
    inv: dict[str, str],
    group: list[dict[str, str]],
    cl_by_id: dict[str, dict[str, str]],
) -> dict:
    inv_pack = normalize.parse_pack(inv.get("pack_string"))
    inv_price = reconcile.money(inv.get("unit_price"))
    qty = reconcile.quantity(inv.get("qty"))

    candidates = []
    impact = Decimal("0.00")
    for m in group:
        cl = cl_by_id.get(m.get("contract_line_id", ""))
        if cl is None:
            continue
        cl_pack = normalize.parse_pack(cl.get("pack_string"))
        cl_price = reconcile.money(cl.get("unit_price"))
        delta = None
        if inv_price is not None and cl_price is not None:
            delta = inv_price - cl_price
            impact = max(impact, abs(delta) * qty)
        candidates.append(
            {
                "contract_line_id": cl["line_id"],
                "raw_description": cl.get("raw_description", ""),
                "pack_string": cl.get("pack_string", ""),
                "normalized_pack": cl_pack.display,
                "raw_code": cl.get("raw_code", ""),
                "unit_price": str(cl_price) if cl_price is not None else "",
                "delta_unit": str(delta) if delta is not None else "",
                "score": float(m.get("confidence") or 0),
                "method": m.get("method", ""),
                "reasoning": m.get("reasoning", ""),
                "match_id": m.get("match_id", ""),
                "pack_agrees": normalize.same_quantity(inv_pack, cl_pack),
                "differing_tokens": sorted(
                    normalize.critical_conflict(
                        inv.get("norm_description") or "",
                        cl.get("norm_description") or "",
                    )
                ),
            }
        )

    top = group[0]
    return {
        "match_id": top.get("match_id", ""),
        "confidence": float(top.get("confidence") or 0),
        "invoice_line": {
            "inv_line_id": inv["inv_line_id"],
            "raw_code": inv.get("raw_code", ""),
            "raw_description": inv.get("raw_description", ""),
            "pack_string": inv.get("pack_string", ""),
            "normalized_pack": inv_pack.display,
            "unit_price": str(inv_price) if inv_price is not None else "",
            "qty": str(qty),
            "source": {
                "doc_id": inv.get("invoice_id", ""),
                "page": _int(inv.get("page")),
                "line_no": _int(inv.get("line_no")),
            },
        },
        "flags": _flags(inv_pack),
        "candidates": candidates,
        "suggested_action": "approve" if float(top.get("confidence") or 0) >= 0.85 else "check",
        "_sort_impact": float(impact),
    }


def _flags(pack: normalize.Pack) -> list[str]:
    """Warnings the reviewer must see before deciding."""
    out = []
    if pack.catch_weight:
        out.append("catch weight: case weight varies, unit price is not directly comparable")
    if pack.ambiguous:
        out.append("ambiguous pack notation: confirm the intended quantity")
    if not pack.resolved and not pack.catch_weight and not pack.ambiguous:
        out.append("pack quantity could not be parsed")
    return out


def _int(value: object) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def write(items: list[dict], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, indent=2), encoding="utf-8")
    return path
