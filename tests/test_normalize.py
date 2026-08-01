"""Pack string and description normalization.

Every case here is a format that actually appears in distributor price files.
When a new one shows up in a real document, add it before fixing the parser.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.stages import normalize as n
from src.stages import reconcile as r


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("2/20 LB", "40 lb"),
        ("40#", "40 lb"),
        ("1/50#", "50 lb"),
        ("4/5 LB", "20 lb"),
        ("24/12 OZ", "18 lb"),
        ("16 OZ", "1 lb"),
        ("2/10.5 LB", "21 lb"),
        ("6 x 5 LB", "30 lb"),
        ("2/20LB", "40 lb"),
        ("6/1 GAL", "6 gal"),
        ("4/1 QT", "1 gal"),
        ("12 CT", "12 ct"),
        ("1 DZ", "12 ct"),
        ("24", "24 ct"),
        ("1 CS", "1 ct"),
    ],
)
def test_pack_quantities(raw, expected):
    assert n.parse_pack(raw).display == expected


def test_different_notations_same_amount():
    """The whole reason this module exists."""
    assert n.same_quantity(n.parse_pack("2/20 LB"), n.parse_pack("40#"))
    assert n.same_quantity(n.parse_pack("24/12 OZ"), n.parse_pack("18 LB"))


def test_similar_notations_different_amount():
    assert not n.same_quantity(n.parse_pack("2/20 LB"), n.parse_pack("20 LB"))
    assert not n.same_quantity(n.parse_pack("6/5 LB"), n.parse_pack("6/1 LB"))


def test_dimensions_never_cross():
    """12 lb is not 12 gallons and must never compare equal."""
    assert not n.same_quantity(n.parse_pack("12 LB"), n.parse_pack("12 GAL"))
    assert not n.same_quantity(n.parse_pack("12 LB"), n.parse_pack("12 CT"))


@pytest.mark.parametrize("raw", ["10 LB AVG", "CW", "40# CW", "RANDOM WT", "5 LB APPROX"])
def test_catch_weight_is_flagged_not_guessed(raw):
    pack = n.parse_pack(raw)
    assert pack.catch_weight
    assert not pack.resolved, "a variable-weight case has no fixed quantity"


def test_half_gallon_ambiguity_is_never_guessed():
    pack = n.parse_pack("1/2 GAL")
    assert pack.ambiguous
    assert not pack.resolved


def test_can_sizes_are_counts_not_weights():
    pack = n.parse_pack("6/#10")
    assert pack.dimension == n.COUNT
    assert pack.quantity == 6
    assert not n.same_quantity(pack, n.parse_pack("6 LB"))


def test_unresolved_never_compares_equal():
    """Silence is the correct answer when the quantity is unknown."""
    assert not n.same_quantity(n.parse_pack("10 LB AVG"), n.parse_pack("10 LB AVG"))


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("CHKN THIGH B/S", "chicken thigh boneless skinless"),
        ("Chicken  Thigh, Bnls/Sknls", "chicken thigh boneless skinless"),
        ("CHKN THIGH BN IN", "chicken thigh bone in"),
        ("GRND BF 80/20", "ground beef 80 20"),
        ("SHRDD CHZ MOZZ", "shredded cheese mozz"),
        ("", ""),
    ],
)
def test_description_normalization(raw, expected):
    assert n.normalize_description(raw) == expected


def test_boneless_and_bone_in_conflict():
    """The single most expensive mistake this system can make."""
    a = n.normalize_description("CHKN THIGH B/S 40#")
    b = n.normalize_description("CHKN THIGH BONE IN 40#")
    assert n.critical_conflict(a, b), "boneless must never auto-match bone-in"


def test_identical_descriptions_do_not_conflict():
    a = n.normalize_description("CHKN THIGH BNLS SKNLS")
    b = n.normalize_description("Chicken Thigh Boneless Skinless")
    assert not n.critical_conflict(a, b)


def test_abbreviations_never_invert_meaning():
    """No expansion may turn a term into its opposite."""
    for raw, forbidden in [("BNLS", "bone in"), ("BN IN", "boneless")]:
        assert forbidden not in n.normalize_description(raw)


# ------------------------------------------------------------- reconcile


def test_variance_is_exact_to_the_cent():
    """Float arithmetic gives 7.320000000000007 here. Decimal does not."""
    v = r.compare("78.42", "71.10", "3")
    assert v.variance_unit == Decimal("7.32")
    assert v.variance_extended == Decimal("21.96")
    assert str(v.variance_unit) == "7.32"


def test_money_parses_real_world_formats():
    assert r.money("$1,234.50") == Decimal("1234.50")
    assert r.money("(12.00)") == Decimal("-12.00")
    assert r.money("") is None
    assert r.money("n/a") is None


def test_undercharge_is_not_a_finding():
    v = r.compare("60.00", "71.10", "3")
    assert not v.overcharged


def test_missing_contract_price_yields_no_variance():
    """No expected price means no claim. Never invent one."""
    v = r.compare("78.42", "", "3")
    assert v.variance_unit is None
    assert not v.overcharged


def test_cost_plus_markups():
    assert r.expected_from_cost_plus(
        Decimal("60.00"), r.MARKUP_PER_CASE, Decimal("4.10")
    ) == Decimal("64.10")
    assert r.expected_from_cost_plus(
        Decimal("60.00"), r.MARKUP_PERCENT, Decimal("7")
    ) == Decimal("64.20")


def test_pack_size_mismatch_restates_the_contract_price():
    """A 20 lb contract case at $40 restates to $80 at a 40 lb invoice pack."""
    v = r.compare_per_base_unit("78.42", 40.0, "40.00", 20.0, "1")
    assert v.expected_unit == Decimal("80.00")
    assert v.variance_unit == Decimal("-1.58")
    assert not v.overcharged


def test_unresolved_pack_blocks_the_comparison():
    v = r.compare_per_base_unit("78.42", None, "40.00", 20.0, "1")
    assert v.variance_unit is None


def test_total_excludes_credits():
    """Netting understates what is owed and invites an argument about scope."""
    over = r.compare("78.42", "71.10", "1")
    under = r.compare("60.00", "71.10", "1")
    assert r.total([over, under]) == Decimal("7.32")
