"""Stage 5: expected vs actual price. DETERMINISTIC ONLY. Never imports llm/.

Invariant #1. Every number that reaches a client report is computed here, by
code that can be read line by line and defended to a distributor's controller.
A language model decided which contract line to compare against; it does not
get to decide what the difference is.

Decimal, not float. 78.42 - 71.10 in binary floating point gives
7.320000000000007. On a report that says a school was overcharged, a stray
trailing digit is the difference between credible and amateur.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENTS = Decimal("0.01")

MARKUP_PER_CASE = "per_case"
MARKUP_PERCENT = "percent"


@dataclass(frozen=True)
class Variance:
    """One price comparison. All money is Decimal, already rounded to cents."""

    expected_unit: Decimal | None
    actual_unit: Decimal
    qty: Decimal
    variance_unit: Decimal | None
    variance_extended: Decimal | None
    basis: str

    @property
    def overcharged(self) -> bool:
        return self.variance_unit is not None and self.variance_unit > 0


def money(value: object) -> Decimal | None:
    """Parse a price into Decimal cents. Returns None on anything unparseable.

    Handles the forms that actually appear in extracted price files:
    "$1,234.50", "(12.00)" for negatives, plain "78.42", and empty.
    """
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value.quantize(CENTS, rounding=ROUND_HALF_UP)
    text = str(value).strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    text = text.strip("()").replace("$", "").replace(",", "").replace(" ", "")
    if not text:
        return None
    try:
        parsed = Decimal(text)
    except InvalidOperation:
        return None
    if negative:
        parsed = -parsed
    return parsed.quantize(CENTS, rounding=ROUND_HALF_UP)


def quantity(value: object) -> Decimal:
    """Parse a line quantity. Unparseable or missing reads as 1, because a
    single unit is the conservative assumption: it never inflates a claim."""
    if value is None or str(value).strip() == "":
        return Decimal("1")
    try:
        return Decimal(str(value).strip().replace(",", ""))
    except InvalidOperation:
        return Decimal("1")


def expected_from_cost_plus(
    landed_cost: Decimal, markup_type: str, markup_value: Decimal
) -> Decimal:
    """Contracted price under a cost-plus agreement.

    >>> expected_from_cost_plus(Decimal("60.00"), MARKUP_PER_CASE, Decimal("4.10"))
    Decimal('64.10')
    >>> expected_from_cost_plus(Decimal("60.00"), MARKUP_PERCENT, Decimal("7"))
    Decimal('64.20')
    """
    if markup_type == MARKUP_PER_CASE:
        result = landed_cost + markup_value
    elif markup_type == MARKUP_PERCENT:
        result = landed_cost * (Decimal("1") + markup_value / Decimal("100"))
    else:
        raise ValueError(f"unknown markup_type {markup_type!r}")
    return result.quantize(CENTS, rounding=ROUND_HALF_UP)


def compare(
    actual_unit: object,
    expected_unit: object,
    qty: object = 1,
    basis: str = "contract_price",
) -> Variance:
    """The core comparison. Positive variance means the client was overcharged.

    >>> v = compare("78.42", "71.10", "3")
    >>> v.variance_unit, v.variance_extended
    (Decimal('7.32'), Decimal('21.96'))
    """
    actual = money(actual_unit)
    if actual is None:
        raise ValueError(f"unparseable invoice price {actual_unit!r}")
    expected = money(expected_unit)
    q = quantity(qty)

    if expected is None:
        return Variance(None, actual, q, None, None, basis)

    diff = (actual - expected).quantize(CENTS, rounding=ROUND_HALF_UP)
    extended = (diff * q).quantize(CENTS, rounding=ROUND_HALF_UP)
    return Variance(expected, actual, q, diff, extended, basis)


def compare_per_base_unit(
    actual_unit: object,
    actual_quantity: float | None,
    expected_unit: object,
    expected_quantity: float | None,
    qty: object = 1,
) -> Variance:
    """Compare two lines whose pack sizes differ.

    A 40 lb case at $78.42 and a 20 lb case at $40.00 are not directly
    comparable; both are converted to price per pound first. Returns a
    Variance with no expected price when either quantity is unknown, which is
    the correct answer for catch weight items rather than a fabricated number.
    """
    actual = money(actual_unit)
    if actual is None:
        raise ValueError(f"unparseable invoice price {actual_unit!r}")
    expected = money(expected_unit)
    q = quantity(qty)

    if expected is None or not actual_quantity or not expected_quantity:
        return Variance(None, actual, q, None, None, "pack_mismatch_unresolved")

    aq = Decimal(str(actual_quantity))
    eq = Decimal(str(expected_quantity))
    if aq <= 0 or eq <= 0:
        return Variance(None, actual, q, None, None, "pack_mismatch_unresolved")

    # Restate the contract price at the invoice's pack size.
    expected_at_invoice_pack = ((expected / eq) * aq).quantize(CENTS, rounding=ROUND_HALF_UP)
    diff = (actual - expected_at_invoice_pack).quantize(CENTS, rounding=ROUND_HALF_UP)
    extended = (diff * q).quantize(CENTS, rounding=ROUND_HALF_UP)
    return Variance(
        expected_at_invoice_pack, actual, q, diff, extended, "normalized_per_base_unit"
    )


def total(variances: list[Variance]) -> Decimal:
    """Sum of extended overcharges. Credits in the client's favour are
    excluded, not netted off. Netting understates what a distributor owes and
    invites an argument about which lines were included."""
    return sum(
        (v.variance_extended for v in variances if v.overcharged),
        Decimal("0.00"),
    ).quantize(CENTS, rounding=ROUND_HALF_UP)
