"""Stage 2: documents to structured rows.

Two paths, and the split matters.

  TABULAR (this file)   CSV, TSV, XLSX. Deterministic column mapping. No model,
                        no API cost, no hallucination surface. Public bid tabs
                        and awarded contracts are overwhelmingly this shape, so
                        corpus mode runs entirely on this path.

  NARRATIVE (llm/)      Scanned PDFs and anything where table structure has to
                        be inferred. Costs money, needs real documents before
                        the prompts mean anything.

The hard part here is not reading the file. It is that every institution's bid
tab labels its columns differently: "Item #", "Product Code", "SYSCO NUMBER",
"Mfr Item". Header matching is fuzzy and reports what it did, because a
silently mismapped price column would corrupt an entire engagement.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Sequence

import yaml

from ..core import ids, storage

# Canonical field -> header spellings seen in the wild. Matching is on the
# normalized form, so case and punctuation do not matter.
DEFAULT_ALIASES: dict[str, list[str]] = {
    "raw_code": [
        "item", "item no", "item number", "item code", "product code", "product no",
        "sysco item", "sysco no", "usf item", "gfs item", "pfg item",
        "distributor item", "sku", "stock number", "catalog number",
        "mfr item", "manufacturer item",
    ],
    "raw_description": [
        "description", "item description", "product description", "product",
        "product name", "item name", "commodity", "commodity description",
    ],
    "pack_string": [
        "pack", "pack size", "pack sz", "pack size", "size", "unit size",
        "case pack", "packaging", "pk size",
    ],
    "unit_price": [
        "price", "unit price", "case price", "bid price", "contract price",
        "net price", "delivered price", "cost", "unit cost", "price per case",
        "awarded price",
    ],
    "uom": ["uom", "unit", "unit of measure", "sell unit", "order unit"],
    "brand": ["brand", "manufacturer", "mfr", "mfg", "vendor brand"],
}

REQUIRED = ("raw_description", "unit_price")


@dataclass
class ColumnMap:
    """The mapping this extractor decided on, and how sure it is.

    Ambiguity and gaps are surfaced rather than swallowed. A bid tab with two
    columns that both look like a price is a document a human should see before
    its numbers reach a report.
    """

    mapping: dict[str, str] = field(default_factory=dict)
    header_row: int = 0
    unmapped_headers: list[str] = field(default_factory=list)
    ambiguous: dict[str, list[str]] = field(default_factory=dict)
    missing_required: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return not self.missing_required and not self.ambiguous

    def describe(self) -> str:
        lines = [f"header row {self.header_row + 1}"]
        for name, header in sorted(self.mapping.items()):
            lines.append(f"  {name:<16} <- {header!r}")
        for name, options in sorted(self.ambiguous.items()):
            lines.append(f"  AMBIGUOUS {name}: {options}")
        for name in self.missing_required:
            lines.append(f"  MISSING {name}")
        return "\n".join(lines)


def _norm_header(text: str) -> str:
    text = (text or "").strip().lower()
    text = text.replace("#", " no ").replace("&", " and ")
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    # "Item Number", "Product No.", "SYSCO NUMBER", "Item Nbr" are one header
    # written four ways. Collapsing them here beats listing every combination
    # of prefix and suffix as an alias.
    text = re.sub(r"\b(number|numbers|num|nbr|no)\b", "no", text)
    return re.sub(r"\s+", " ", text).strip()


def load_format(path: str | Path | None) -> dict[str, Any]:
    """Load a per-distributor hint file from config/formats/.

    A format file adds alias spellings and can pin the header row. It never
    replaces the defaults, so a new distributor works out of the box and earns
    a hint file only when it does not.
    """
    if not path:
        return {}
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text:
        return {}
    return yaml.safe_load(text) or {}


def detect_columns(
    rows: Sequence[Sequence[str]],
    fmt: dict[str, Any] | None = None,
    search_depth: int = 12,
) -> ColumnMap:
    """Find the header row and map its columns onto canonical fields.

    Bid tabs routinely carry several rows of title block above the real header,
    so the header is searched for rather than assumed to be row one.
    """
    fmt = fmt or {}
    aliases = {k: list(v) for k, v in DEFAULT_ALIASES.items()}
    for name, extra in (fmt.get("columns") or {}).items():
        aliases.setdefault(name, []).extend(extra)
    lookup = {
        _norm_header(alias): name
        for name, spellings in aliases.items()
        for alias in spellings
    }

    pinned = fmt.get("header_row")
    candidates = [pinned - 1] if pinned else list(range(min(search_depth, len(rows))))

    best: ColumnMap | None = None
    for index in candidates:
        if index < 0 or index >= len(rows):
            continue
        found = _map_row(rows[index], lookup)
        found.header_row = index
        if found.usable:
            return found
        if best is None or len(found.mapping) > len(best.mapping):
            best = found
    return best or ColumnMap(missing_required=list(REQUIRED))


def _map_row(row: Sequence[str], lookup: dict[str, str]) -> ColumnMap:
    hits: dict[str, list[str]] = {}
    unmapped: list[str] = []

    for cell in row:
        header = str(cell or "").strip()
        if not header:
            continue
        norm = _norm_header(header)
        name = lookup.get(norm)
        if name is None:
            # Substring fallback: "sysco item no" contains "item no".
            for alias, candidate in lookup.items():
                if alias and (alias in norm or norm in alias):
                    name = candidate
                    break
        if name is None:
            unmapped.append(header)
        else:
            hits.setdefault(name, []).append(header)

    mapping = {f: h[0] for f, h in hits.items() if len(h) == 1}
    ambiguous = {f: h for f, h in hits.items() if len(h) > 1}
    missing = [f for f in REQUIRED if f not in mapping]
    return ColumnMap(
        mapping=mapping,
        unmapped_headers=unmapped,
        ambiguous=ambiguous,
        missing_required=missing,
    )


def read_rows(path: str | Path) -> list[list[str]]:
    """Every cell as a string.

    Excel numeric coercion is undone deliberately: an item code stored as a
    number must come back as "0040", not 40.
    """
    path = Path(path)
    suffix = path.suffix.lower()

    if suffix in (".csv", ".tsv", ".txt"):
        delimiter = "\t" if suffix == ".tsv" else ","
        with path.open(newline="", encoding="utf-8-sig", errors="replace") as fh:
            return [list(row) for row in csv.reader(fh, delimiter=delimiter)]

    if suffix in (".xlsx", ".xlsm"):
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("openpyxl needed for .xlsx; pip install openpyxl") from exc
        book = load_workbook(path, read_only=True, data_only=True)
        sheet = book[book.sheetnames[0]]
        out = [[_cell(c) for c in row] for row in sheet.iter_rows(values_only=True)]
        book.close()
        return out

    raise ValueError(f"no tabular reader for {suffix!r}; PDFs go through the LLM path")


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def extract_contract_lines(
    doc_path: str | Path,
    contract_id: str,
    fmt_path: str | Path | None = None,
) -> tuple[list[dict[str, str]], ColumnMap]:
    """Pull contract lines out of a tabular document.

    Returns the rows and the column map that produced them. Callers are meant
    to inspect the map: a mapping this function is unsure about gets reported,
    never guessed past.
    """
    rows = read_rows(doc_path)
    if not rows:
        return [], ColumnMap(missing_required=list(REQUIRED))

    fmt = load_format(fmt_path)
    colmap = detect_columns(rows, fmt)
    if not colmap.usable:
        return [], colmap

    header = [str(c or "").strip() for c in rows[colmap.header_row]]
    index = {name: header.index(h) for name, h in colmap.mapping.items()}

    out: list[dict[str, str]] = []
    for offset, row in enumerate(rows[colmap.header_row + 1 :], start=1):
        record = {name: _at(row, i) for name, i in index.items()}
        if not record.get("raw_description", "").strip():
            continue
        if not record.get("unit_price", "").strip():
            continue
        line_no = colmap.header_row + 1 + offset
        out.append(
            {
                "line_id": ids.contract_line_id(contract_id, 1, line_no),
                "contract_id": contract_id,
                "raw_code": record.get("raw_code", "").strip(),
                "raw_description": record.get("raw_description", "").strip(),
                "pack_string": record.get("pack_string", "").strip(),
                "unit_price": record.get("unit_price", "").strip(),
                "uom": record.get("uom", "").strip(),
                "page": "1",
                "line_no": str(line_no),
                # Deterministic extraction. No model judgement is involved, so
                # confidence is 1.0 and means it.
                "extraction_confidence": "1.000",
                "norm_description": "",
                "norm_quantity": "",
                "norm_unit": "",
                "canonical_id": "",
            }
        )
    return out, colmap


def _at(row: Sequence[str], index: int) -> str:
    try:
        return str(row[index] or "")
    except IndexError:
        return ""


def write_contract_lines(rows: Iterable[dict[str, str]], engagement: str) -> int:
    rows = list(rows)
    storage.upsert_rows("contract_lines", rows, key="line_id", engagement=engagement)
    return len(rows)


def ensure_contract(
    engagement: str,
    doc_id: str,
    buyer: str,
    distributor: str,
    pricing_model: str = "",
    markup_type: str = "",
    markup_value: str = "",
    effective_from: str = "",
    effective_to: str = "",
) -> str:
    """Create or update the contract header its lines hang off."""
    contract_id = ids.make_id("contract", doc_id)
    row = {
        "contract_id": contract_id,
        "doc_id": doc_id,
        "buyer": buyer,
        "distributor": distributor,
        "effective_from": effective_from,
        "effective_to": effective_to,
        "pricing_model": pricing_model,
        "markup_type": markup_type,
        "markup_value": markup_value,
    }
    storage.upsert_rows("contracts", [row], key="contract_id", engagement=engagement)
    return contract_id
