"""Table schemas and column definitions for all CSV tables.

Single source of truth for column order and names. Every reader and writer
goes through here, so a schema change is one edit rather than twelve.
"""

from __future__ import annotations

# ---------------------------------------------------------------- master

CANONICAL_ITEMS = [
    "canonical_id",
    "name",
    "category",
    "base_unit",
    "pack_config",
    "created_at",
]

ITEM_ALIASES = [
    "alias_id",
    "canonical_id",
    "source_org",
    "raw_code",
    "raw_description",
    "pack_string",
    "confidence",
    "created_by",
    "created_at",
    "engagement_id",
]

# --------------------------------------------------------------- staging

DOCUMENTS = [
    "doc_id",
    "path",
    "sha256",
    "doc_type",
    "source_org",
    "ingested_at",
]

CONTRACTS = [
    "contract_id",
    "doc_id",
    "buyer",
    "distributor",
    "effective_from",
    "effective_to",
    "pricing_model",
    "markup_type",
    "markup_value",
]

CONTRACT_LINES = [
    "line_id",
    "contract_id",
    "raw_code",
    "raw_description",
    "pack_string",
    "unit_price",
    "uom",
    "page",
    "line_no",
    "extraction_confidence",
    "norm_description",
    "norm_quantity",
    "norm_unit",
    "canonical_id",
]

INVOICES = [
    "invoice_id",
    "doc_id",
    "contract_id",
    "invoice_number",
    "invoice_date",
]

INVOICE_LINES = [
    "inv_line_id",
    "invoice_id",
    "raw_code",
    "raw_description",
    "pack_string",
    "qty",
    "unit_price",
    "extended_price",
    "page",
    "line_no",
    "extraction_confidence",
    "norm_description",
    "norm_quantity",
    "norm_unit",
]

MATCHES = [
    "match_id",
    "inv_line_id",
    "contract_line_id",
    "canonical_id",
    "method",
    "confidence",
    "status",
    "reasoning",
]

REVIEW_DECISIONS = [
    "decision_id",
    "match_id",
    "decision",
    "reviewer",
    "decided_at",
    "note",
]

EXCEPTIONS = [
    "exception_id",
    "inv_line_id",
    "match_id",
    "failure_mode",
    "expected_price",
    "actual_price",
    "variance_unit",
    "variance_extended",
    "evidence_ref",
    "confidence_tier",
]

# ----------------------------------------------------------- enumerations

# Match provenance. Records HOW a match was made, which is what lets you
# later audit whether a number came from a lookup or from a model.
METHOD_EXACT_CODE = "exact_code"
METHOD_NORM_DESC = "norm_desc"
METHOD_LLM = "llm_adjudicated"
METHOD_MANUAL = "manual"

MATCH_AUTO = "auto_accepted"
MATCH_PENDING = "pending_review"
MATCH_APPROVED = "approved"
MATCH_REJECTED = "rejected"
MATCH_UNMATCHED = "unmatched"

DECISION_APPROVE = "approve"
DECISION_REJECT = "reject"
DECISION_NEW_ITEM = "new_item"
DECISION_SKIP = "skip"

# Active failure modes. Three only, per DECISIONS.md. Deferred modes are
# listed in ARCHITECTURE.md and get added when actually observed.
FM_MARKUP_DRIFT = "MARKUP_DRIFT"
FM_OFF_CONTRACT_SUB = "OFF_CONTRACT_SUBSTITUTION"
FM_NO_CONTRACT_REF = "NO_CONTRACT_REFERENCE"

ACTIVE_FAILURE_MODES = (FM_MARKUP_DRIFT, FM_OFF_CONTRACT_SUB, FM_NO_CONTRACT_REF)

TIER_HIGH = "high"
TIER_MEDIUM = "medium"
TIER_LOW = "low"

DOC_CONTRACT = "contract"
DOC_INVOICE = "invoice"
DOC_PRICE_FILE = "price_file"

TABLES = {
    "canonical_items": CANONICAL_ITEMS,
    "item_aliases": ITEM_ALIASES,
    "documents": DOCUMENTS,
    "contracts": CONTRACTS,
    "contract_lines": CONTRACT_LINES,
    "invoices": INVOICES,
    "invoice_lines": INVOICE_LINES,
    "matches": MATCHES,
    "review_decisions": REVIEW_DECISIONS,
    "exceptions": EXCEPTIONS,
}

MASTER_TABLES = frozenset({"canonical_items", "item_aliases"})


def columns(table: str) -> list[str]:
    """Column list for a table.

    Raises on unknown names so a typo fails loudly instead of silently
    creating a stray CSV.
    """
    if table not in TABLES:
        raise KeyError(f"unknown table {table!r}; known: {sorted(TABLES)}")
    return list(TABLES[table])
