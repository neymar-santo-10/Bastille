"""The matching cascade.

Fixtures here are fabricated, not real client data. They exist to prove the
control flow, not to validate accuracy. Accuracy is measured by evals/ against
hand-labeled lines from real documents, and none of these tests substitute for
that.
"""

from __future__ import annotations

import pytest

from src.core import schemas
from src.stages import normalize, resolve


def _cl(line_id, code, desc, pack, price):
    return {
        "line_id": line_id,
        "contract_id": "ct_1",
        "raw_code": code,
        "raw_description": desc,
        "pack_string": pack,
        "unit_price": price,
        "norm_description": normalize.normalize_description(desc),
        "canonical_id": f"ci_{line_id}",
        "page": "1",
        "line_no": line_id[-1],
    }


def _il(code, desc, pack, price, qty="1"):
    return {
        "inv_line_id": "il_1",
        "invoice_id": "inv_1",
        "raw_code": code,
        "raw_description": desc,
        "pack_string": pack,
        "unit_price": price,
        "qty": qty,
        "norm_description": normalize.normalize_description(desc),
        "page": "3",
        "line_no": "17",
    }


CONTRACT = [
    _cl("cl_1183", "4451390", "CHKN THIGH B/S 40#", "40#", "71.10"),
    _cl("cl_1190", "4451400", "CHKN THIGH BONE IN 40#", "40#", "52.80"),
    _cl("cl_2001", "8890021", "SHRDD CHZ MOZZARELLA", "4/5 LB", "38.25"),
]


def _run(inv, adjudicator=None, contract=CONTRACT):
    by_code, by_desc = resolve.build_contract_index(contract)
    return resolve.resolve_line(
        inv, "SYSCO", {}, by_code, by_desc, contract, adjudicator=adjudicator
    )


def test_step1_exact_code_auto_accepts():
    cands, status = _run(_il("4451390", "CHICKEN THIGH BNLS SKNLS", "2/20 LB", "78.42"))
    assert status == schemas.MATCH_AUTO
    assert cands[0].contract_line_id == "cl_1183"
    assert cands[0].method == schemas.METHOD_EXACT_CODE


def test_duplicate_codes_go_to_a_human():
    """Same code on two contract lines usually means a mid-term price change.
    Auto-picking would silently choose which price counts as correct, which is
    the exact question under audit."""
    contract = CONTRACT + [_cl("cl_1184", "4451390", "CHKN THIGH B/S 40#", "40#", "74.00")]
    cands, status = _run(_il("4451390", "CHKN THIGH B/S", "40#", "78.42"), contract=contract)
    assert status == schemas.MATCH_PENDING
    assert len(cands) == 2


def test_step2_matches_across_pack_notations():
    """No shared item code, but 2/20 LB and 40# are the same forty pounds."""
    cands, status = _run(_il("999999", "CHKN THIGH B/S 40#", "2/20 LB", "78.42"))
    assert cands[0].contract_line_id == "cl_1183"
    assert cands[0].method == schemas.METHOD_NORM_DESC
    assert status == schemas.MATCH_AUTO


def test_boneless_never_matches_bone_in():
    """The expensive mistake. A bone-in match here would fabricate a $25
    overcharge that the distributor disproves in one email."""
    cands, _ = _run(_il("999999", "CHKN THIGH BNLS SKNLS", "40#", "78.42"))
    assert all(c.contract_line_id != "cl_1190" for c in cands)


def test_no_plausible_line_is_itself_a_finding():
    cands, status = _run(_il("777777", "SPARKLING WATER LIME", "24/12 OZ", "18.00"))
    assert status == schemas.MATCH_UNMATCHED
    assert cands == []


def test_shortlist_drops_conflicting_products():
    inv_desc = normalize.normalize_description("CHKN THIGH BNLS SKNLS")
    pack = normalize.parse_pack("40#")
    shortlist = resolve.shortlist_candidates(inv_desc, pack, CONTRACT)
    assert all(row["line_id"] != "cl_1190" for row, _ in shortlist)


def test_adjudicator_is_optional_and_off_by_default():
    """With no adjudicator wired the shortlist goes to a human rather than
    being guessed at. This is the default and it is the safe default."""
    cands, status = _run(_il("999999", "SHREDDED CHEESE MOZZARELLA BAG", "4/5 LB", "41.00"))
    assert status == schemas.MATCH_PENDING
    assert cands and cands[0].contract_line_id == "cl_2001"


def test_adjudicator_result_is_used_when_supplied():
    def fake(invoice_line, candidates):
        return resolve.Candidate(
            contract_line_id=candidates[0]["line_id"],
            canonical_id=candidates[0]["canonical_id"],
            score=0.97,
            method=schemas.METHOD_LLM,
            reasoning="fixture",
        )

    cands, status = _run(
        _il("999999", "SHREDDED CHEESE MOZZARELLA BAG", "4/5 LB", "41.00"), adjudicator=fake
    )
    assert status == schemas.MATCH_AUTO
    assert cands[0].method == schemas.METHOD_LLM


def test_alias_index_is_scoped_by_org():
    """Sysco 4451390 and US Foods 4451390 are unrelated products."""
    index = resolve.build_alias_index(
        [
            {"source_org": "SYSCO", "raw_code": "4451390", "canonical_id": "ci_a"},
            {"source_org": "USFOODS", "raw_code": "4451390", "canonical_id": "ci_b"},
        ]
    )
    assert index[("SYSCO", "4451390")] == "ci_a"
    assert index[("USFOODS", "4451390")] == "ci_b"


@pytest.mark.parametrize(
    "confidence,expected",
    [(0.99, schemas.TIER_HIGH), (0.83, schemas.TIER_MEDIUM), (0.40, schemas.TIER_LOW)],
)
def test_confidence_tiers(confidence, expected):
    assert resolve.tier(confidence) == expected
