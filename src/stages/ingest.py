"""Stage 1: accept files, hash them, record originals.

Nothing here reads document contents. The job is only to record that a file
exists, what it hashes to, and where it came from. Content extraction is
stage 2.

Re-ingesting the same file is a no-op because doc_id is derived from the
content hash. That matters more than it sounds: a client sending the same
invoice batch twice would otherwise double every variance in the report.
"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

from ..core import ids, provenance, schemas, storage

_EXTENSIONS = {".pdf", ".csv", ".xlsx", ".xls", ".txt", ".tsv"}


def ingest_path(
    source: str | Path,
    engagement: str,
    doc_type: str,
    source_org: str,
    copy_into_raw: bool = True,
) -> list[dict[str, str]]:
    """Ingest a file or a directory of files.

    Returns the document rows written. Rows already present are returned
    unchanged rather than duplicated.
    """
    if doc_type not in (schemas.DOC_CONTRACT, schemas.DOC_INVOICE, schemas.DOC_PRICE_FILE):
        raise ValueError(f"unknown doc_type {doc_type!r}")

    source = Path(source)
    files = _collect(source)
    if not files:
        raise FileNotFoundError(f"no ingestable files under {source}")

    existing = {r["doc_id"]: r for r in storage.read_table("documents", engagement)}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    written: list[dict[str, str]] = []

    for path in files:
        sha = provenance.hash_file(path)
        did = ids.doc_id(sha)
        if did in existing:
            written.append(existing[did])
            continue

        stored = _store(path, engagement, did) if copy_into_raw else path
        row = {
            "doc_id": did,
            "path": str(stored),
            "sha256": sha,
            "doc_type": doc_type,
            "source_org": source_org,
            "ingested_at": now,
        }
        existing[did] = row
        written.append(row)

    storage.write_table("documents", existing.values(), engagement)
    return written


def _collect(source: Path) -> list[Path]:
    if source.is_file():
        return [source] if source.suffix.lower() in _EXTENSIONS else []
    return sorted(p for p in source.rglob("*") if p.is_file() and p.suffix.lower() in _EXTENSIONS)


def _store(path: Path, engagement: str, did: str) -> Path:
    """Copy into data/raw under the doc_id, preserving the original suffix.

    Originals are never edited in place (invariant #2). The copy is what the
    pipeline reads, so a client can move or delete their source files without
    invalidating an engagement.
    """
    dest_dir = storage._root() / "data" / "raw" / engagement
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{did}{path.suffix.lower()}"
    if not dest.exists():
        shutil.copy2(path, dest)
    return dest
