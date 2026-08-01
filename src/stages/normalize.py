"""Stage 3: units, pack sizes, descriptions to internal vocabulary. No LLM.

This stage decides whether "2/20 LB" and "40#" are the same amount of food.
Everything downstream depends on getting that right, and every function here
is deterministic and unit tested.

Pack notation convention
------------------------
Distributors write packs as PACKS/SIZE UNIT. "6/5 LB" is six five-pound bags,
thirty pounds total. This trips people up because "1/2 GAL" reads like half a
gallon in English but means two gallons in a price file. That specific pattern
is flagged ambiguous rather than guessed at, because guessing wrong on a
volume item invents a 4x price variance out of nothing.

Catch weight
------------
Some products ship at variable weight and are priced per pound: cheese, primal
cuts, portioned meat. A case marked CW or AVG has no fixed quantity, so unit
price comparison is invalid without the actual shipped weight. These are
flagged, never silently normalized. Reporting a variance on a catch weight item
you did not weigh is how you hand a distributor an easy rebuttal.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ----------------------------------------------------------------- units

WEIGHT = "weight"
VOLUME = "volume"
COUNT = "count"

BASE_UNIT = {WEIGHT: "lb", VOLUME: "gal", COUNT: "ct"}

# unit token -> (dimension, multiplier into base unit)
_UNITS: dict[str, tuple[str, float]] = {
    "lb": (WEIGHT, 1.0),
    "lbs": (WEIGHT, 1.0),
    "pound": (WEIGHT, 1.0),
    "pounds": (WEIGHT, 1.0),
    "#": (WEIGHT, 1.0),
    "oz": (WEIGHT, 1.0 / 16.0),
    "ounce": (WEIGHT, 1.0 / 16.0),
    "ounces": (WEIGHT, 1.0 / 16.0),
    "g": (WEIGHT, 1.0 / 453.59237),
    "gr": (WEIGHT, 1.0 / 453.59237),
    "gram": (WEIGHT, 1.0 / 453.59237),
    "grams": (WEIGHT, 1.0 / 453.59237),
    "kg": (WEIGHT, 2.20462262185),
    "gal": (VOLUME, 1.0),
    "gallon": (VOLUME, 1.0),
    "gallons": (VOLUME, 1.0),
    "qt": (VOLUME, 0.25),
    "quart": (VOLUME, 0.25),
    "quarts": (VOLUME, 0.25),
    "pt": (VOLUME, 0.125),
    "pint": (VOLUME, 0.125),
    "pints": (VOLUME, 0.125),
    "flz": (VOLUME, 1.0 / 128.0),
    "floz": (VOLUME, 1.0 / 128.0),
    "fzo": (VOLUME, 1.0 / 128.0),
    "l": (VOLUME, 0.264172052358),
    "ltr": (VOLUME, 0.264172052358),
    "liter": (VOLUME, 0.264172052358),
    "litre": (VOLUME, 0.264172052358),
    "ml": (VOLUME, 0.000264172052358),
    "ct": (COUNT, 1.0),
    "count": (COUNT, 1.0),
    "cnt": (COUNT, 1.0),
    "ea": (COUNT, 1.0),
    "each": (COUNT, 1.0),
    "pc": (COUNT, 1.0),
    "pcs": (COUNT, 1.0),
    "piece": (COUNT, 1.0),
    "pieces": (COUNT, 1.0),
    "dz": (COUNT, 12.0),
    "doz": (COUNT, 12.0),
    "dozen": (COUNT, 12.0),
    "bag": (COUNT, 1.0),
    "bg": (COUNT, 1.0),
    "can": (COUNT, 1.0),
    "cn": (COUNT, 1.0),
    "jar": (COUNT, 1.0),
    "btl": (COUNT, 1.0),
    "bottle": (COUNT, 1.0),
    "pk": (COUNT, 1.0),
    "pkg": (COUNT, 1.0),
    "tub": (COUNT, 1.0),
    "loaf": (COUNT, 1.0),
    "tray": (COUNT, 1.0),
    "cs": (COUNT, 1.0),
    "case": (COUNT, 1.0),
    "cases": (COUNT, 1.0),
}

# Can sizes are their own vocabulary. A #10 can is a standard container, not a
# weight: drained contents differ by product. Treated as a count unit so that
# 6/#10 compares against 6/#10 and never against a pound figure.
_CAN_SIZES = {"#10", "#5", "#300", "#303", "#2", "#2.5"}

# Markers meaning "the weight in this case varies".
_CATCH_WEIGHT = re.compile(
    r"(?:^|[\s/(-])(cw|c/w|avg|av|approx|rw|random\s*wt|variable)(?:[\s/).-]|$)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Pack:
    """A parsed pack string.

    quantity/unit are None whenever the string could not be resolved to a
    definite amount. That is a normal outcome, not a failure: catch weight and
    ambiguous packs are supposed to end up here so a human sees them.
    """

    raw: str
    packs: float | None = None
    size: float | None = None
    unit: str | None = None
    dimension: str | None = None
    quantity: float | None = None
    catch_weight: bool = False
    ambiguous: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def resolved(self) -> bool:
        return self.quantity is not None and not self.catch_weight

    @property
    def display(self) -> str:
        if not self.resolved:
            return "unresolved"
        return f"{_trim(self.quantity)} {self.unit}"


def _trim(value: float | None) -> str:
    """Format a float without trailing noise. 40.0 -> '40', 10.5 -> '10.5'."""
    if value is None:
        return ""
    rounded = round(value, 4)
    if abs(rounded - round(rounded)) < 1e-9:
        return str(int(round(rounded)))
    return f"{rounded:g}"


_NUM = r"\d+(?:\.\d+)?"
# "6/5 LB", "2 / 20LB", "24/12 OZ"
_RE_PACKS_SIZE_UNIT = re.compile(
    rf"^\s*({_NUM})\s*[/xX×]\s*({_NUM})\s*([a-zA-Z#]+)\s*$"
)
# "40 LB", "12CT", "5#"
_RE_SIZE_UNIT = re.compile(rf"^\s*({_NUM})\s*([a-zA-Z#]+)\s*$")
# "40#" handled above; "#10" style can sizes
_RE_CAN = re.compile(r"^\s*(?:({num})\s*[/xX×]\s*)?(#\d+(?:\.\d+)?)\s*$".format(num=_NUM))
# bare "24" with no unit
_RE_BARE = re.compile(rf"^\s*({_NUM})\s*$")


def parse_pack(raw: str | None) -> Pack:
    """Parse a distributor pack string into a comparable quantity.

    >>> parse_pack("2/20 LB").display
    '40 lb'
    >>> parse_pack("40#").display
    '40 lb'
    >>> parse_pack("24/12 OZ").display
    '18 lb'
    >>> parse_pack("6/#10").packs
    6.0
    >>> parse_pack("10 LB AVG").catch_weight
    True
    """
    text = (raw or "").strip()
    if not text:
        return Pack(raw=text, notes=("empty",))

    notes: list[str] = []

    catch = bool(_CATCH_WEIGHT.search(text))
    if catch:
        notes.append("catch weight marker present; case weight varies")
        text = _CATCH_WEIGHT.sub(" ", text).strip(" /-")

    cleaned = re.sub(r"\s+", " ", text).strip()

    # Can sizes first: "6/#10" must not be read as 6 packs of size 10.
    m = _RE_CAN.match(cleaned)
    if m and m.group(2).lower() in _CAN_SIZES:
        packs = float(m.group(1)) if m.group(1) else 1.0
        notes.append(f"{m.group(2)} can size treated as a count unit")
        return Pack(
            raw=raw or "",
            packs=packs,
            size=1.0,
            unit="ct",
            dimension=COUNT,
            quantity=packs,
            catch_weight=catch,
            notes=tuple(notes),
        )

    m = _RE_PACKS_SIZE_UNIT.match(cleaned)
    if m:
        packs, size, unit_raw = float(m.group(1)), float(m.group(2)), m.group(3)
        resolved = _resolve_unit(unit_raw)
        if resolved is None:
            notes.append(f"unrecognised unit {unit_raw!r}")
            return Pack(raw=raw or "", packs=packs, size=size, catch_weight=catch,
                        notes=tuple(notes))
        dimension, multiplier, canonical = resolved
        # "1/2 GAL" is the classic trap: pack notation says two gallons,
        # plain English says half a gallon. Never guess.
        ambiguous = packs == 1.0 and size == 2.0 and dimension == VOLUME
        if ambiguous:
            notes.append("'1/2' is ambiguous: 2 units by pack notation, half a unit in prose")
        return Pack(
            raw=raw or "",
            packs=packs,
            size=size,
            unit=BASE_UNIT[dimension],
            dimension=dimension,
            quantity=None if (catch or ambiguous) else packs * size * multiplier,
            catch_weight=catch,
            ambiguous=ambiguous,
            notes=tuple(notes + ([] if canonical == unit_raw.lower() else [f"unit {unit_raw!r}"])),
        )

    m = _RE_SIZE_UNIT.match(cleaned)
    if m:
        size, unit_raw = float(m.group(1)), m.group(2)
        resolved = _resolve_unit(unit_raw)
        if resolved is None:
            notes.append(f"unrecognised unit {unit_raw!r}")
            return Pack(raw=raw or "", size=size, catch_weight=catch, notes=tuple(notes))
        dimension, multiplier, _ = resolved
        return Pack(
            raw=raw or "",
            packs=1.0,
            size=size,
            unit=BASE_UNIT[dimension],
            dimension=dimension,
            quantity=None if catch else size * multiplier,
            catch_weight=catch,
            notes=tuple(notes),
        )

    m = _RE_BARE.match(cleaned)
    if m:
        notes.append("no unit given; assumed count")
        size = float(m.group(1))
        return Pack(
            raw=raw or "",
            packs=1.0,
            size=size,
            unit="ct",
            dimension=COUNT,
            quantity=None if catch else size,
            catch_weight=catch,
            notes=tuple(notes),
        )

    notes.append("unparsed")
    return Pack(raw=raw or "", catch_weight=catch, notes=tuple(notes))


def _resolve_unit(token: str) -> tuple[str, float, str] | None:
    key = token.strip().lower().rstrip(".")
    if key in _UNITS:
        dimension, multiplier = _UNITS[key]
        return dimension, multiplier, key
    # "20LB" arrives here as "lb" already, but "20lb." or "20 lbs" may not.
    key = re.sub(r"[^a-z#]", "", key)
    if key in _UNITS:
        dimension, multiplier = _UNITS[key]
        return dimension, multiplier, key
    return None


def same_quantity(a: Pack, b: Pack, tolerance: float = 0.01) -> bool:
    """Do two packs describe the same amount?

    Unresolved packs never compare equal. Silence is the correct answer when
    the quantity is unknown; a human decides those.
    """
    if not (a.resolved and b.resolved):
        return False
    if a.dimension != b.dimension:
        return False
    if a.quantity == 0 or b.quantity == 0:
        return a.quantity == b.quantity
    return abs(a.quantity - b.quantity) / max(a.quantity, b.quantity) <= tolerance


# ----------------------------------------------------------- descriptions

# Expansions are one-directional and never map a term to its opposite.
# Every entry here is a pure abbreviation, which is why "BNIN" expands to
# "BONE IN" and nothing expands to "BONELESS" except boneless abbreviations.
_ABBREV = [
    (r"\bb/?s\b", "boneless skinless"),
    (r"\bbnls?\b", "boneless"),
    (r"\bbnless\b", "boneless"),
    (r"\bblss\b", "boneless"),
    (r"\bbn\s?in\b", "bone in"),
    (r"\bbnin\b", "bone in"),
    (r"\bskls?\b", "skinless"),
    (r"\bsknls?\b", "skinless"),
    (r"\bskinls\b", "skinless"),
    (r"\bchkn?\b", "chicken"),
    (r"\bchick\b", "chicken"),
    (r"\bbf\b", "beef"),
    (r"\bprk\b", "pork"),
    (r"\btrky\b", "turkey"),
    (r"\bchz\b", "cheese"),
    (r"\bchse\b", "cheese"),
    (r"\bfrz?n\b", "frozen"),
    (r"\bfzn\b", "frozen"),
    (r"\bfrsh\b", "fresh"),
    (r"\bwhl\b", "whole"),
    (r"\bhlf\b", "half"),
    (r"\bslcd?\b", "sliced"),
    (r"\bshrdd?\b", "shredded"),
    (r"\bdcd\b", "diced"),
    (r"\bchpd\b", "chopped"),
    (r"\bgrnd\b", "ground"),
    (r"\bbrst\b", "breast"),
    (r"\bthgh\b", "thigh"),
    (r"\btndr\b", "tender"),
    (r"\bckd\b", "cooked"),
    (r"\bunckd\b", "uncooked"),
    (r"\bsmkd\b", "smoked"),
    (r"\bbrd\b", "breaded"),
    (r"\bw/o\b", "without"),
    (r"\bw/\b", "with"),
    (r"\blg\b", "large"),
    (r"\bmed\b", "medium"),
    (r"\bsml?\b", "small"),
    (r"\bveg\b", "vegetable"),
    (r"\bvegg?ie\b", "vegetable"),
    (r"\btom\b", "tomato"),
    (r"\bmarin\b", "marinara"),
    (r"\bital\b", "italian"),
    (r"\bindiv\b", "individual"),
    (r"\bwrp\b", "wrapped"),
    (r"\bnat\b", "natural"),
    (r"\bprem\b", "premium"),
    (r"\bassrt?d?\b", "assorted"),
    (r"\bcs\b", "case"),
]
_ABBREV = [(re.compile(p, re.IGNORECASE), r) for p, r in _ABBREV]

# Words carrying no distinguishing signal. Kept short on purpose: an
# over-eager stopword list is how "no sugar added" becomes "sugar added".
_STOPWORDS = {"the", "and", "a", "an", "of", "brand", "product", "item"}

# Tokens that MUST agree between two lines for them to be the same product.
# These are the pairs that look similar and price very differently. resolve.py
# uses this as a hard gate before any scoring happens.
CRITICAL_TOKENS = frozenset(
    {
        "boneless", "bone", "skinless", "skin",
        "cooked", "uncooked", "raw", "breaded", "smoked",
        "frozen", "fresh", "canned", "dried",
        "white", "dark", "whole", "ground", "sliced", "shredded", "diced",
        "large", "medium", "small", "jumbo",
        "salted", "unsalted", "sweetened", "unsweetened",
        "regular", "diet", "lite", "light", "reduced", "fat", "free",
        "organic", "halal", "kosher", "gluten",
        "thigh", "breast", "leg", "wing", "drumstick", "tender",
    }
)


def normalize_description(raw: str | None) -> str:
    """Canonical form of an item description.

    >>> normalize_description("CHKN THIGH B/S 40#")
    'chicken thigh boneless skinless 40#'
    >>> normalize_description("Chicken  Thigh, Bnls/Sknls")
    'chicken thigh boneless skinless'
    """
    text = (raw or "").strip().lower()
    if not text:
        return ""
    text = text.replace("&", " and ")
    for pattern, replacement in _ABBREV:
        text = pattern.sub(replacement, text)
    # Keep # and . because "#10" and "10.5" are meaningful. Drop the rest.
    text = re.sub(r"[^a-z0-9#. ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    tokens = [t for t in text.split(" ") if t and t not in _STOPWORDS]
    return " ".join(tokens)


def critical_tokens(normalized: str) -> frozenset[str]:
    """The distinguishing tokens present in a normalized description.

    >>> sorted(critical_tokens("chicken thigh boneless skinless"))
    ['boneless', 'skinless', 'thigh']
    """
    return frozenset(t for t in normalized.split(" ") if t in CRITICAL_TOKENS)


def critical_conflict(a: str, b: str) -> frozenset[str]:
    """Critical tokens present on one side and absent on the other.

    A non-empty result means these are different products and must never be
    auto-matched. Boneless against bone-in is the case that pays for this
    whole function.
    """
    ta, tb = critical_tokens(a), critical_tokens(b)
    return (ta - tb) | (tb - ta)


# Pack information leaks into description fields constantly: "CHKN THIGH B/S
# 40#" carries its own pack size. Left in, it splits one product into several
# groups depending on which institution's typist included it.
#
# Numbers are matched only when attached to a unit. Bare numbers survive,
# because "80 20" in ground beef is a lean grade, not packaging, and 80/20
# against 90/10 is a real price difference.
_PACK_NOISE = re.compile(
    r"\d+(?:\.\d+)?\s*[/x×]?\s*#\d+(?:\.\d+)?"      # 6/#10, 6 #10
    r"|#\d+(?:\.\d+)?"                              # #10
    r"|\b\d+(?:\.\d+)?\s*(?:[/x×]?\s*\d+(?:\.\d+)?\s*)?"
    r"(?:lb|lbs|oz|ct|cnt|cs|case|gal|qt|pt|kg|ml|dz|doz|ea|pk|pkg)\b"
    r"|\b\d+(?:\.\d+)?\s*#",                        # 40#
    re.IGNORECASE,
)


def grouping_key(raw: str | None) -> str:
    """Order-insensitive key for grouping the same product across sources.

    Two differences from normalize_description, both scoped to grouping only:

      * pack noise is stripped, so "GRND BF 80/20 4/10 LB" and "GRND BF 80/20"
        land together
      * tokens are sorted, so "TOMATO DICED CANNED" and "DICED TOMATO CANNED"
        land together

    Sorting is safe here because the critical-token gate still separates the
    pairs that must never merge. It is deliberately NOT applied inside
    normalize_description, where word order carries meaning a reader needs.

    >>> grouping_key("TOMATO DICED CANNED")
    'canned diced tomato'
    >>> grouping_key("DICED TOMATO CANNED")
    'canned diced tomato'
    >>> grouping_key("CHKN THIGH B/S 40#")
    'boneless chicken skinless thigh'
    >>> grouping_key("GRND BF 80/20 4/10 LB")
    '20 80 beef ground'
    """
    text = normalize_description(raw)
    if not text:
        return ""
    text = _PACK_NOISE.sub(" ", text)
    return " ".join(sorted({t for t in text.split() if t}))
