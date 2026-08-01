"""Stage 6: bucket each variance by failure mode.

Three modes only, per DECISIONS.md. The deferred six are listed in
ARCHITECTURE.md and get implemented when a real engagement actually surfaces
them. Buckets that have never been populated are dead weight, and worse, they
invite forcing a finding into a category that does not fit.

Classification is what turns "you were charged $7.32 more" into a sentence a
director can act on. MARKUP_DRIFT goes to the distributor's contract manager.
NO_CONTRACT_REFERENCE usually goes to the client's own buyer.
"""

from __future__ import annotations

from decimal import Decimal

from ..core import ids, provenance, schemas
from . import reconcile, resolve
from .reconcile import Variance

# Below this, a variance is rounding or a legitimate small adjustment, not a
# finding. Reporting pennies destroys credibility on the lines that matter.
MATERIALITY_UNIT = Decimal("0.02")
MATERIALITY_EXTENDED = Decimal("1.00")


def classify(
    variance: Variance,
    matched: bool,
    method: str,
    contract_price_exists: bool,
    pack_matches: bool,
) -> str | None:
    """Assign a failure mode, or None when the line is clean.

    The order of these checks is the logic. A line with no contract reference
    cannot also be markup drift, because there is no markup to drift from.
    """
    if not matched or not contract_price_exists:
        return schemas.FM_NO_CONTRACT_REF

    if variance.variance_unit is None:
        return None  # nothing computable, so nothing claimable

    if not variance.overcharged:
        return None

    if abs(variance.variance_unit) < MATERIALITY_UNIT:
        return None
    if variance.variance_extended is not None and abs(
        variance.variance_extended
    ) < MATERIALITY_EXTENDED:
        return None

    # A different pack shipped than the contract covers. The price may be fine
    # for what arrived; the point is that what arrived is not what was priced.
    if not pack_matches:
        return schemas.FM_OFF_CONTRACT_SUB

    return schemas.FM_MARKUP_DRIFT


def make_exception_row(
    inv_line_id: str,
    match_id: str,
    failure_mode: str,
    variance: Variance,
    invoice_ref: provenance.SourceRef,
    contract_ref: provenance.SourceRef | None,
    confidence: float,
) -> dict[str, str]:
    """An exception row, carrying its own evidence.

    Every field a distributor would ask about is on the row. If a claim cannot
    be reconstructed from this, it does not belong in the report.
    """
    return {
        "exception_id": ids.exception_id(inv_line_id, failure_mode),
        "inv_line_id": inv_line_id,
        "match_id": match_id,
        "failure_mode": failure_mode,
        "expected_price": str(variance.expected_unit) if variance.expected_unit is not None else "",
        "actual_price": str(variance.actual_unit),
        "variance_unit": str(variance.variance_unit) if variance.variance_unit is not None else "",
        "variance_extended": str(variance.variance_extended)
        if variance.variance_extended is not None
        else "",
        "evidence_ref": provenance.evidence_ref(invoice_ref, contract_ref),
        "confidence_tier": resolve.tier(confidence),
    }


def summarize(exceptions: list[dict[str, str]]) -> dict[str, object]:
    """Totals by failure mode and confidence tier.

    High-tier total is the number that goes on the cover page. Medium and low
    are disclosed separately rather than folded in. Under-claiming is the
    policy: report what can be defended line by line, never the larger figure
    that cannot.
    """
    by_mode: dict[str, Decimal] = {}
    by_tier: dict[str, Decimal] = {}
    counts: dict[str, int] = {}

    for row in exceptions:
        amount = reconcile.money(row.get("variance_extended")) or Decimal("0.00")
        mode = row.get("failure_mode", "")
        tier_ = row.get("confidence_tier", "")
        by_mode[mode] = by_mode.get(mode, Decimal("0.00")) + amount
        by_tier[tier_] = by_tier.get(tier_, Decimal("0.00")) + amount
        counts[mode] = counts.get(mode, 0) + 1

    return {
        "exception_count": len(exceptions),
        "by_failure_mode": {k: str(v) for k, v in sorted(by_mode.items())},
        "by_confidence_tier": {k: str(v) for k, v in sorted(by_tier.items())},
        "counts_by_mode": counts,
        "defensible_total": str(by_tier.get(schemas.TIER_HIGH, Decimal("0.00"))),
        "total_including_unreviewed": str(
            sum(by_tier.values(), Decimal("0.00"))
        ),
    }
