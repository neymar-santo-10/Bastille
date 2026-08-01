"""Tabular extraction and corpus benchmarking.

The fixtures are three fabricated bid tabs in three different layouts, because
the real difficulty is not parsing a CSV. It is that every institution labels
its columns differently and buries the header under a title block.
"""

from __future__ import annotations

import textwrap
from pathlib import Path

import pytest

from src.stages import corpus, extract
from src.stages import normalize as n

WESTFIELD = """\
WESTFIELD SCHOOL DISTRICT
Food Distribution Bid Tabulation FY2026
Awarded to Sysco Northeast

Item #,Product Description,Pack Size,Awarded Price,UOM
4451390,CHKN THIGH B/S 40#,40#,71.10,CS
8890021,SHRDD CHZ MOZZARELLA,4/5 LB,38.25,CS
7710055,GRND BF 80/20,4/10 LB,104.00,CS
5540012,TOMATO DICED CANNED,6/#10,28.40,CS
"""

RIVERMONT = """\
Rivermont College Dining - Prime Vendor Award
SYSCO NUMBER,ITEM DESCRIPTION,PACK,UNIT PRICE
4451390,CHICKEN THIGH BONELESS SKINLESS,2/20 LB,78.42
8890021,SHREDDED CHEESE MOZZARELLA,4/5 LB,41.00
7710055,GROUND BEEF 80/20,4/10 LB,109.60
5540012,DICED TOMATO CANNED,6/#10,31.10
"""

COLDBROOK = """\
Product Code,Description,Pack Sz,Case Price
CB-1001,CHKN THIGH BNLS SKNLS,4/10 LB,68.00
CB-2002,SHRDD CHZ MOZZARELLA,4/5 LB,36.90
CB-3003,GRND BF 80/20,2/10 LB,53.50
CB-4004,TOMATO DICED CANNED,6/#10,27.95
"""


@pytest.fixture
def tabs(tmp_path: Path) -> dict[str, Path]:
    out = {}
    for name, body in (
        ("westfield", WESTFIELD),
        ("rivermont", RIVERMONT),
        ("coldbrook", COLDBROOK),
    ):
        path = tmp_path / f"{name}.csv"
        path.write_text(body, encoding="utf-8")
        out[name] = path
    return out


# ------------------------------------------------------------- extraction


def test_header_found_beneath_a_title_block(tabs):
    """Bid tabs put the real header several rows down. Assuming row one would
    silently produce zero lines from a perfectly good document."""
    rows, colmap = extract.extract_contract_lines(tabs["westfield"], "ct_w")
    assert colmap.header_row == 4
    assert len(rows) == 4


def test_three_layouts_map_to_the_same_fields(tabs):
    for name in ("westfield", "rivermont", "coldbrook"):
        rows, colmap = extract.extract_contract_lines(tabs[name], f"ct_{name}")
        assert colmap.usable, colmap.describe()
        assert "raw_description" in colmap.mapping
        assert "unit_price" in colmap.mapping
        assert len(rows) == 4, name


def test_header_spellings_vary_wildly(tabs):
    _, w = extract.extract_contract_lines(tabs["westfield"], "ct_w")
    _, r = extract.extract_contract_lines(tabs["rivermont"], "ct_r")
    _, c = extract.extract_contract_lines(tabs["coldbrook"], "ct_c")
    assert w.mapping["unit_price"] == "Awarded Price"
    assert r.mapping["unit_price"] == "UNIT PRICE"
    assert c.mapping["unit_price"] == "Case Price"
    assert r.mapping["raw_code"] == "SYSCO NUMBER"


def test_ambiguous_price_columns_are_reported_not_guessed(tmp_path):
    """Two columns that both look like a price is a document a human should
    see. Picking one silently could corrupt a whole engagement."""
    path = tmp_path / "amb.csv"
    path.write_text("Description,Unit Price,Case Price\nX,1.00,2.00\n", encoding="utf-8")
    rows, colmap = extract.extract_contract_lines(path, "ct_x")
    assert not colmap.usable
    assert "unit_price" in colmap.ambiguous
    assert rows == []


def test_missing_required_column_yields_nothing(tmp_path):
    path = tmp_path / "nop.csv"
    path.write_text("Notes,Comment\nfoo,bar\n", encoding="utf-8")
    rows, colmap = extract.extract_contract_lines(path, "ct_x")
    assert rows == []
    assert "raw_description" in colmap.missing_required


def test_priceless_and_blank_rows_are_skipped(tmp_path):
    path = tmp_path / "gaps.csv"
    path.write_text(
        "Description,Pack,Price\nGOOD ITEM,40#,10.00\n,40#,11.00\nNO PRICE,40#,\n",
        encoding="utf-8",
    )
    rows, _ = extract.extract_contract_lines(path, "ct_x")
    assert len(rows) == 1
    assert rows[0]["raw_description"] == "GOOD ITEM"


def test_line_ids_are_stable_across_reruns(tabs):
    a, _ = extract.extract_contract_lines(tabs["westfield"], "ct_w")
    b, _ = extract.extract_contract_lines(tabs["westfield"], "ct_w")
    assert [r["line_id"] for r in a] == [r["line_id"] for r in b]


def test_tabular_extraction_claims_full_confidence(tabs):
    """No model judgement is involved, so 1.0 is honest rather than optimistic."""
    rows, _ = extract.extract_contract_lines(tabs["coldbrook"], "ct_c")
    assert all(r["extraction_confidence"] == "1.000" for r in rows)


def test_format_hints_extend_defaults(tmp_path):
    path = tmp_path / "odd.csv"
    path.write_text("Artikel,Bezeichnung,Preis\n1,THING,5.00\n", encoding="utf-8")
    fmt = tmp_path / "fmt.yaml"
    fmt.write_text(
        textwrap.dedent(
            """
            columns:
              raw_code: ["artikel"]
              raw_description: ["bezeichnung"]
              unit_price: ["preis"]
            """
        ),
        encoding="utf-8",
    )
    rows, colmap = extract.extract_contract_lines(path, "ct_x", fmt_path=fmt)
    assert colmap.usable
    assert len(rows) == 1


# --------------------------------------------------------------- grouping


@pytest.mark.parametrize(
    "a,b",
    [
        ("TOMATO DICED CANNED", "DICED TOMATO CANNED"),
        ("CHKN THIGH B/S 40#", "CHICKEN THIGH BONELESS SKINLESS"),
        ("SHRDD CHZ MOZZARELLA 4/5 LB", "SHREDDED CHEESE MOZZARELLA"),
        ("GRND BF 80/20 4/10 LB", "GROUND BEEF 80/20"),
        ("DICED TOMATO 6/#10", "TOMATO DICED"),
    ],
)
def test_same_product_groups_together(a, b):
    assert n.grouping_key(a) == n.grouping_key(b)


@pytest.mark.parametrize(
    "a,b",
    [
        ("GRND BF 80/20", "GRND BF 90/10"),
        ("CHKN THIGH B/S", "CHKN THIGH BONE IN"),
        ("CHZ SHRDD MOZZARELLA", "CHZ SHRDD CHEDDAR"),
        ("BEEF PATTY COOKED", "BEEF PATTY RAW"),
    ],
)
def test_different_products_stay_apart(a, b):
    assert n.grouping_key(a) != n.grouping_key(b)


def test_grouping_does_not_reorder_normal_descriptions():
    """Sorting is scoped to the grouping key. normalize_description keeps word
    order, because a reviewer reads that field."""
    assert n.normalize_description("TOMATO DICED") != n.normalize_description("DICED TOMATO")


# ----------------------------------------------------------------- corpus


def _load(tabs, tmp_path, monkeypatch):
    monkeypatch.setenv("BASTILLE_DATA_ROOT", str(tmp_path / "root"))
    specs = [
        ("westfield", "Westfield SD", "Sysco", "6.00"),
        ("rivermont", "Rivermont College", "Sysco", "9.25"),
        ("coldbrook", "Coldbrook Univ", "US Foods", "3.50"),
    ]
    engs = []
    for name, buyer, dist, markup in specs:
        eng = f"corp_{name}"
        cid = extract.ensure_contract(
            eng, f"d_{name}", buyer, dist, "cost_plus", "per_case", markup
        )
        rows, _ = extract.extract_contract_lines(tabs[name], cid)
        extract.write_contract_lines(rows, eng)
        engs.append(eng)
    return engs


def test_markup_comparison_ranks_institutions(tabs, tmp_path, monkeypatch):
    engs = _load(tabs, tmp_path, monkeypatch)
    result = corpus.markup_comparison(corpus.collect_contracts(engs))
    per_case = result["per_case"]
    assert per_case["institutions"] == 3
    assert per_case["low"] == "3.50"
    assert per_case["high"] == "9.25"
    assert [r["buyer"] for r in per_case["ranked"]][0] == "Coldbrook Univ"


def test_markup_types_are_never_averaged_together(tmp_path, monkeypatch):
    """A $4.10 per-case markup and a 7% markup are not comparable numbers."""
    monkeypatch.setenv("BASTILLE_DATA_ROOT", str(tmp_path / "root2"))
    extract.ensure_contract("e1", "d1", "A", "Sysco", "cost_plus", "per_case", "4.10")
    extract.ensure_contract("e2", "d2", "B", "Sysco", "cost_plus", "percent", "7")
    result = corpus.markup_comparison(corpus.collect_contracts(["e1", "e2"]))
    assert set(result) == {"per_case", "percent"}


def test_price_comparison_normalizes_across_pack_sizes(tabs, tmp_path, monkeypatch):
    """Coldbrook's 2/10 LB case at $53.50 and Westfield's 4/10 LB at $104.00
    are comparable only per pound."""
    engs = _load(tabs, tmp_path, monkeypatch)
    rows = corpus.price_comparison(corpus.collect_prices(engs))
    beef = next(r for r in rows if "beef" in r["group_key"])
    assert beef["institutions"] == 3
    by_buyer = {e["buyer"]: e["per_unit"] for e in beef["by_institution"]}
    assert by_buyer["Coldbrook Univ"] == "2.6750"
    assert by_buyer["Westfield SD"] == "2.6000"


def test_all_four_shared_items_are_compared(tabs, tmp_path, monkeypatch):
    """Different abbreviations, word orders, and pack sizes across three
    institutions must still resolve to four comparable items."""
    engs = _load(tabs, tmp_path, monkeypatch)
    rows = corpus.price_comparison(corpus.collect_prices(engs))
    assert len(rows) == 4
    assert all(r["institutions"] == 3 for r in rows)


def test_thin_samples_are_withheld(tabs, tmp_path, monkeypatch):
    """Two data points produce a median that is just the average of whichever
    two schools happened to be in the sample."""
    engs = _load(tabs, tmp_path, monkeypatch)
    rows = corpus.price_comparison(corpus.collect_prices(engs), min_peers=4)
    assert rows == []


def test_buyer_summary_flags_positions_above_median(tabs, tmp_path, monkeypatch):
    engs = _load(tabs, tmp_path, monkeypatch)
    rows = corpus.price_comparison(corpus.collect_prices(engs))
    summary = corpus.summarize_for_buyer(rows, "Rivermont College")
    assert summary["items_compared"] == 4
    assert summary["above_peer_median"] == 4
    assert summary["worst"][0]["above_median_pct"] > 0
    assert "question, not a finding" in summary["caveat"]


def test_catch_weight_lines_are_excluded_from_benchmarks(tmp_path, monkeypatch):
    """No fixed quantity means no price per unit, so no comparison."""
    monkeypatch.setenv("BASTILLE_DATA_ROOT", str(tmp_path / "root3"))
    path = tmp_path / "cw.csv"
    path.write_text("Description,Pack,Price\nBRISKET,10 LB AVG,80.00\n", encoding="utf-8")
    cid = extract.ensure_contract("e_cw", "d_cw", "A", "Sysco")
    rows, _ = extract.extract_contract_lines(path, cid)
    extract.write_contract_lines(rows, "e_cw")
    assert corpus.collect_prices(["e_cw"]) == []
