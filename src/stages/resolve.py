"""Stage 4: match invoice lines to contract lines. Confidence-scored.

The cascade, cheapest first:

    1. exact code match against item_aliases      free
    2. normalized description + pack match        free
    3. candidate search, LLM adjudicates          costs money
    4. no candidate                               review queue

Step 3 is deliberately pluggable and defaults to off. Prompts cannot be tuned
without real documents, and an untuned adjudicator would fill item_aliases with
guesses that then compound into every later engagement.

The economic thesis lives here. Engagement one runs mostly at step 3.
Engagement twenty runs mostly at step 1, because the alias table has already
seen those items. Marginal cost falls with every client.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol, Sequence

from ..core import ids, schemas
from . import normalize

# Confidence routing. Placeholders until real match distributions exist;
# see ARCHITECTURE.md. Raising AUTO_ACCEPT means more review and less risk.
AUTO_ACCEPT = 0.95
REVIEW_FLOOR = 0.70


@dataclass(frozen=True)
class Candidate:
    contract_line_id: str
    canonical_id: str
    score: float
    method: str
    reasoning: str


class Adjudicator(Protocol):
    """Step 3. Given one invoice line and some plausible contract lines,
    return a scored pick or None. Implemented in src/llm/, injected here so
    this module never imports the LLM layer directly."""

    def __call__(
        self, invoice_line: dict[str, str], candidates: Sequence[dict[str, str]]
    ) -> Candidate | None: ...


def build_alias_index(aliases: Sequence[dict[str, str]]) -> dict[tuple[str, str], str]:
    """(source_org, raw_code) -> canonical_id.

    Scoped by org because distributor item numbers are not globally unique.
    Sysco 4451390 and US Foods 4451390 are unrelated products, and collapsing
    them would be a silent, expensive error.
    """
    index: dict[tuple[str, str], str] = {}
    for row in aliases:
        code = (row.get("raw_code") or "").strip().upper()
        org = (row.get("source_org") or "").strip().upper()
        if code and row.get("canonical_id"):
            index[(org, code)] = row["canonical_id"]
    return index


def build_contract_index(
    contract_lines: Sequence[dict[str, str]],
) -> tuple[dict[str, list[dict]], dict[str, list[dict]]]:
    """Two lookups over contract lines: by raw code, and by normalized
    description. Both built once per engagement rather than per line."""
    by_code: dict[str, list[dict]] = {}
    by_desc: dict[str, list[dict]] = {}
    for row in contract_lines:
        code = (row.get("raw_code") or "").strip().upper()
        if code:
            by_code.setdefault(code, []).append(row)
        desc = row.get("norm_description") or normalize.normalize_description(
            row.get("raw_description")
        )
        if desc:
            by_desc.setdefault(desc, []).append(row)
    return by_code, by_desc


def resolve_line(
    invoice_line: dict[str, str],
    source_org: str,
    alias_index: dict[tuple[str, str], str],
    by_code: dict[str, list[dict]],
    by_desc: dict[str, list[dict]],
    contract_lines: Sequence[dict[str, str]],
    adjudicator: Adjudicator | None = None,
) -> tuple[list[Candidate], str]:
    """Run the cascade for one invoice line.

    Returns (candidates ranked best first, status). An empty candidate list
    with status UNMATCHED means no contract line plausibly covers this
    purchase, which is itself a finding.
    """
    inv_code = (invoice_line.get("raw_code") or "").strip().upper()
    inv_desc = invoice_line.get("norm_description") or normalize.normalize_description(
        invoice_line.get("raw_description")
    )
    inv_pack = normalize.parse_pack(invoice_line.get("pack_string"))
    org = (source_org or "").strip().upper()

    # --- step 1: exact code -------------------------------------------------
    hits = by_code.get(inv_code, []) if inv_code else []
    if len(hits) == 1:
        row = hits[0]
        return (
            [
                Candidate(
                    contract_line_id=row["line_id"],
                    canonical_id=row.get("canonical_id", "")
                    or alias_index.get((org, inv_code), ""),
                    score=1.0,
                    method=schemas.METHOD_EXACT_CODE,
                    reasoning="Item code appears once in the contract.",
                )
            ],
            schemas.MATCH_AUTO,
        )
    if len(hits) > 1:
        # Same code, several contract lines. Usually a price change mid-term.
        # A human picks; auto-selecting would silently choose which price to
        # call correct, which is the whole question under audit.
        cands = [
            Candidate(
                contract_line_id=r["line_id"],
                canonical_id=r.get("canonical_id", ""),
                score=0.90,
                method=schemas.METHOD_EXACT_CODE,
                reasoning="Item code matches several contract lines; likely a price change or duplicate listing.",
            )
            for r in hits
        ]
        return cands, schemas.MATCH_PENDING

    # --- step 2: normalized description + pack ------------------------------
    scored: list[Candidate] = []
    for row in by_desc.get(inv_desc, []):
        conflict = normalize.critical_conflict(
            inv_desc, row.get("norm_description") or ""
        )
        if conflict:
            continue
        pack = normalize.parse_pack(row.get("pack_string"))
        if normalize.same_quantity(inv_pack, pack):
            scored.append(
                Candidate(
                    contract_line_id=row["line_id"],
                    canonical_id=row.get("canonical_id", ""),
                    score=0.97,
                    method=schemas.METHOD_NORM_DESC,
                    reasoning=f"Description and pack agree; both normalize to {inv_pack.display}.",
                )
            )
        elif inv_pack.resolved and pack.resolved:
            continue  # same words, different amount: a different pack, not a match
        else:
            scored.append(
                Candidate(
                    contract_line_id=row["line_id"],
                    canonical_id=row.get("canonical_id", ""),
                    score=0.80,
                    method=schemas.METHOD_NORM_DESC,
                    reasoning="Description agrees but pack could not be resolved; confirm the quantity.",
                )
            )
    if scored:
        scored.sort(key=lambda c: c.score, reverse=True)
        status = (
            schemas.MATCH_AUTO
            if scored[0].score >= AUTO_ACCEPT and len(scored) == 1
            else schemas.MATCH_PENDING
        )
        return scored, status

    # --- step 3: candidate search, then adjudication ------------------------
    shortlist = shortlist_candidates(inv_desc, inv_pack, contract_lines)
    if not shortlist:
        return [], schemas.MATCH_UNMATCHED
    if adjudicator is None:
        # No adjudicator wired: hand the shortlist to a human rather than
        # guessing. This is the default and it is the safe default.
        return (
            [
                Candidate(
                    contract_line_id=r["line_id"],
                    canonical_id=r.get("canonical_id", ""),
                    score=round(s, 3),
                    method=schemas.METHOD_NORM_DESC,
                    reasoning=_shortlist_reason(inv_pack, r),
                )
                for r, s in shortlist
            ],
            schemas.MATCH_PENDING,
        )
    picked = adjudicator(invoice_line, [r for r, _ in shortlist])
    if picked is None:
        return [], schemas.MATCH_UNMATCHED
    status = schemas.MATCH_AUTO if picked.score >= AUTO_ACCEPT else schemas.MATCH_PENDING
    return [picked], status


def shortlist_candidates(
    inv_desc: str,
    inv_pack: normalize.Pack,
    contract_lines: Sequence[dict[str, str]],
    limit: int = 3,
    floor: float = 0.30,
) -> list[tuple[dict[str, str], float]]:
    """Cheap lexical shortlist, before anything expensive runs.

    Token overlap on the normalized description, boosted when the pack
    quantities agree. Lines with a critical token conflict are dropped
    outright: bone-in against boneless never reaches a model or a human.
    """
    inv_tokens = set(inv_desc.split()) - {""}
    if not inv_tokens:
        return []
    out: list[tuple[dict[str, str], float]] = []
    for row in contract_lines:
        desc = row.get("norm_description") or normalize.normalize_description(
            row.get("raw_description")
        )
        if not desc:
            continue
        if normalize.critical_conflict(inv_desc, desc):
            continue
        tokens = set(desc.split())
        union = inv_tokens | tokens
        if not union:
            continue
        score = len(inv_tokens & tokens) / len(union)
        if normalize.same_quantity(inv_pack, normalize.parse_pack(row.get("pack_string"))):
            score = min(0.94, score + 0.25)
        if score >= floor:
            out.append((row, score))
    out.sort(key=lambda pair: pair[1], reverse=True)
    return out[:limit]


def _shortlist_reason(inv_pack: normalize.Pack, row: dict[str, str]) -> str:
    pack = normalize.parse_pack(row.get("pack_string"))
    if normalize.same_quantity(inv_pack, pack):
        return f"Similar description; both packs normalize to {inv_pack.display}."
    if inv_pack.resolved and pack.resolved:
        return f"Similar description but packs differ: {inv_pack.display} against {pack.display}."
    return "Similar description; pack quantity unresolved on at least one side."


def make_match_row(
    invoice_line: dict[str, str],
    candidate: Candidate | None,
    status: str,
) -> dict[str, str]:
    """A candidate plus its invoice line, as a matches table row."""
    inv_id = invoice_line["inv_line_id"]
    cl_id = candidate.contract_line_id if candidate else ""
    return {
        "match_id": ids.match_id(inv_id, cl_id or None),
        "inv_line_id": inv_id,
        "contract_line_id": cl_id,
        "canonical_id": candidate.canonical_id if candidate else "",
        "method": candidate.method if candidate else "",
        "confidence": f"{candidate.score:.3f}" if candidate else "0.000",
        "status": status,
        "reasoning": candidate.reasoning if candidate else "No plausible contract line found.",
    }


def tier(confidence: float) -> str:
    if confidence >= AUTO_ACCEPT:
        return schemas.TIER_HIGH
    if confidence >= REVIEW_FLOOR:
        return schemas.TIER_MEDIUM
    return schemas.TIER_LOW
