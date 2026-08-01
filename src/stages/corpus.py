"""Corpus mode: compare contract terms and prices across institutions.

Runs on contracts alone. No invoices, no client relationship, no permission
needed beyond what is already public. That is the point: this is the only part
of the system that produces a sellable artifact before anyone has said yes.

What it answers is the question a dining director cannot currently answer at
all. They know what they pay. They have no way to know whether it is good.
Every peer is in the same position, which is the information asymmetry the GPO
industry is built on.

Two outputs:

  markup comparison   contract terms side by side. Structural, high signal, and
                      usually obtainable even when line pricing is redacted.
                      "You pay cost plus $6.00, three peers pay cost plus
                      $3.50" tells a director more than ten thousand line items.

  price comparison    per-item peer median for items appearing in several
                      contracts. Higher resolution, but only as good as the
                      item matching underneath it.

Caveat that belongs on every artifact this produces: a price difference is not
automatically a bad deal. Volume, delivery frequency, drop size, and service
level all move the number legitimately. This finds questions, not verdicts.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable, Sequence

from ..core import storage
from . import normalize, reconcile

# An item needs prices from at least this many institutions before a median
# means anything. Two data points produce a median that is just the average of
# whichever two schools happened to be in the sample.
MIN_PEERS = 3


@dataclass(frozen=True)
class MarkupTerm:
    buyer: str
    distributor: str
    pricing_model: str
    markup_type: str
    markup_value: str
    effective_from: str
    effective_to: str
    line_count: int

    @property
    def comparable(self) -> Decimal | None:
        """Markup as a number, when the type allows comparison.

        Per-case and percentage markups are not directly comparable to each
        other; a percentage is only meaningful against a cost basis this corpus
        does not have. They get grouped separately rather than converted.
        """
        try:
            return Decimal(str(self.markup_value).strip().replace("$", "").replace("%", ""))
        except Exception:
            return None


def collect_contracts(engagements: Sequence[str]) -> list[MarkupTerm]:
    """Read contract headers across engagements into comparable terms."""
    out: list[MarkupTerm] = []
    for eng in engagements:
        line_counts: dict[str, int] = {}
        for line in storage.read_table("contract_lines", eng):
            cid = line.get("contract_id", "")
            line_counts[cid] = line_counts.get(cid, 0) + 1
        for row in storage.read_table("contracts", eng):
            out.append(
                MarkupTerm(
                    buyer=row.get("buyer", ""),
                    distributor=row.get("distributor", ""),
                    pricing_model=row.get("pricing_model", ""),
                    markup_type=row.get("markup_type", ""),
                    markup_value=row.get("markup_value", ""),
                    effective_from=row.get("effective_from", ""),
                    effective_to=row.get("effective_to", ""),
                    line_count=line_counts.get(row.get("contract_id", ""), 0),
                )
            )
    return out


def markup_comparison(terms: Sequence[MarkupTerm]) -> dict[str, object]:
    """Group markup terms by type and rank them.

    Grouping by markup_type is not cosmetic. Averaging a $4.10 per-case markup
    against a 7% markup produces a number that means nothing.
    """
    groups: dict[str, list[MarkupTerm]] = {}
    for term in terms:
        groups.setdefault(term.markup_type or "unspecified", []).append(term)

    out: dict[str, object] = {}
    for markup_type, members in sorted(groups.items()):
        values = [(t, t.comparable) for t in members]
        numeric = [v for _, v in values if v is not None]
        ranked = sorted(
            (t for t, v in values if v is not None),
            key=lambda t: t.comparable or Decimal("0"),
        )
        out[markup_type] = {
            "institutions": len(members),
            "median": str(_median(numeric)) if numeric else None,
            "low": str(min(numeric)) if numeric else None,
            "high": str(max(numeric)) if numeric else None,
            "ranked": [
                {
                    "buyer": t.buyer,
                    "distributor": t.distributor,
                    "markup": t.markup_value,
                    "effective_from": t.effective_from,
                    "contract_lines": t.line_count,
                }
                for t in ranked
            ],
            "unquantified": [
                {"buyer": t.buyer, "distributor": t.distributor, "markup": t.markup_value}
                for t, v in values
                if v is None
            ],
        }
    return out


@dataclass(frozen=True)
class PriceObservation:
    buyer: str
    distributor: str
    engagement: str
    raw_description: str
    pack_string: str
    unit_price: Decimal
    normalized_quantity: float
    unit: str


def collect_prices(engagements: Sequence[str]) -> list[PriceObservation]:
    """Read every contract line across engagements as a price observation.

    Lines whose pack cannot be resolved are dropped. Comparing a $78 case
    against another $78 case is meaningless when one holds twice as much, and
    catch weight items have no fixed quantity at all.
    """
    out: list[PriceObservation] = []
    for eng in engagements:
        contracts = {c["contract_id"]: c for c in storage.read_table("contracts", eng)}
        for line in storage.read_table("contract_lines", eng):
            price = reconcile.money(line.get("unit_price"))
            if price is None or price <= 0:
                continue
            pack = normalize.parse_pack(line.get("pack_string"))
            if not pack.resolved or not pack.quantity:
                continue
            contract = contracts.get(line.get("contract_id", ""), {})
            out.append(
                PriceObservation(
                    buyer=contract.get("buyer", eng),
                    distributor=contract.get("distributor", ""),
                    engagement=eng,
                    raw_description=line.get("raw_description", ""),
                    pack_string=line.get("pack_string", ""),
                    unit_price=price,
                    normalized_quantity=float(pack.quantity),
                    unit=pack.unit or "",
                )
            )
    return out


def _group_key(obs: PriceObservation) -> str:
    """Items group on their order-insensitive description plus base unit.

    Pack size is excluded from the key because comparison happens on price per
    base unit, so a 40 lb case and a 20 lb case of the same product belong in
    one group. Word order is ignored too: "TOMATO DICED CANNED" and "DICED
    TOMATO CANNED" are one item written by two typists.
    """
    return f"{normalize.grouping_key(obs.raw_description)}|{obs.unit}"


def price_comparison(
    observations: Sequence[PriceObservation], min_peers: int = MIN_PEERS
) -> list[dict[str, object]]:
    """Peer median price per base unit, for items several institutions buy.

    One row per item group, sorted by how many institutions contributed, so the
    most defensible comparisons appear first.
    """
    groups: dict[str, list[PriceObservation]] = {}
    for obs in observations:
        groups.setdefault(_group_key(obs), []).append(obs)

    rows: list[dict[str, object]] = []
    for key, members in groups.items():
        buyers = {m.buyer for m in members}
        if len(buyers) < min_peers:
            continue

        per_unit = {}
        for m in members:
            value = (m.unit_price / Decimal(str(m.normalized_quantity))).quantize(
                Decimal("0.0001")
            )
            # One institution buying the same item twice contributes once,
            # at its lower price, rather than skewing the median.
            if m.buyer not in per_unit or value < per_unit[m.buyer][0]:
                per_unit[m.buyer] = (value, m)

        values = sorted(v for v, _ in per_unit.values())
        median = _median(values)
        _, unit = key.split("|", 1)

        rows.append(
            {
                "item": _label(members),
                "group_key": key.split("|", 1)[0],
                "unit": unit,
                "institutions": len(per_unit),
                "median_per_unit": str(median),
                "low_per_unit": str(values[0]),
                "high_per_unit": str(values[-1]),
                "spread_pct": _spread(values[0], values[-1]),
                "by_institution": [
                    {
                        "buyer": buyer,
                        "distributor": obs.distributor,
                        "pack_string": obs.pack_string,
                        "case_price": str(obs.unit_price),
                        "per_unit": str(value),
                        "vs_median_pct": _delta_pct(value, median),
                    }
                    for buyer, (value, obs) in sorted(
                        per_unit.items(), key=lambda kv: kv[1][0]
                    )
                ],
            }
        )

    rows.sort(key=lambda r: (r["institutions"], r["spread_pct"] or 0), reverse=True)
    return rows


def _label(members: Sequence[PriceObservation]) -> str:
    """A readable name for an item group.

    The group key is sorted and stripped, which makes it a good key and a bad
    label: ground beef 80/20 keys as "20 80 beef ground". The longest raw
    description in the group is used instead, since the fullest spelling is
    usually the clearest one.
    """
    descriptions = [m.raw_description.strip() for m in members if m.raw_description.strip()]
    if not descriptions:
        return "(unnamed)"
    return max(descriptions, key=len)


def _median(values: Iterable[Decimal]) -> Decimal:
    values = sorted(values)
    if not values:
        return Decimal("0")
    return Decimal(str(statistics.median(values))).quantize(Decimal("0.0001"))


def _spread(low: Decimal, high: Decimal) -> float | None:
    if low <= 0:
        return None
    return round(float((high - low) / low * 100), 1)


def _delta_pct(value: Decimal, median: Decimal) -> float | None:
    if median <= 0:
        return None
    return round(float((value - median) / median * 100), 1)


def summarize_for_buyer(
    rows: Sequence[dict[str, object]], buyer: str
) -> dict[str, object]:
    """One institution's position against its peers.

    This is the pitch artifact. Items where a buyer sits above the peer median
    are the conversation; the count of items compared is what makes it
    credible.
    """
    above: list[dict[str, object]] = []
    below = 0
    compared = 0

    for row in rows:
        entry = next(
            (e for e in row["by_institution"] if e["buyer"] == buyer), None  # type: ignore[index]
        )
        if entry is None:
            continue
        compared += 1
        delta = entry.get("vs_median_pct")
        if delta is None:
            continue
        if delta > 0:
            above.append(
                {
                    "item": row["item"],
                    "unit": row["unit"],
                    "your_per_unit": entry["per_unit"],
                    "peer_median": row["median_per_unit"],
                    "above_median_pct": delta,
                    "peers": row["institutions"],
                }
            )
        else:
            below += 1

    above.sort(key=lambda r: r["above_median_pct"], reverse=True)
    return {
        "buyer": buyer,
        "items_compared": compared,
        "above_peer_median": len(above),
        "at_or_below_peer_median": below,
        "worst": above[:25],
        "caveat": "A price above the peer median is a question, not a finding. "
        "Volume, drop size, delivery frequency, and service level all move the "
        "number legitimately.",
    }
