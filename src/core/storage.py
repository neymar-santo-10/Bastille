"""Storage interface: read_table, write_table, append_row.

The whole point of this module is that it is the ONLY place that knows data
lives in CSV files. When row counts make CSV painful, rewrite the bodies of
these functions against SQLite and nothing else in the codebase changes.

Two deliberate choices:

  * stdlib `csv`, not pandas. pandas infers types on read, which silently turns
    the item code "0040" into the integer 40 and "1.10" into a float that may
    round-trip as "1.1". Item codes and prices are the two things that must
    survive a round trip byte-for-byte. Everything here is a string; callers
    convert at the point of use.

  * Atomic writes. Write to a temp file in the same directory, then rename.
    A crash mid-write leaves the previous good file intact rather than a
    half-written table.
"""

from __future__ import annotations

import csv
import os
import tempfile
from pathlib import Path
from typing import Iterable, Iterator

from . import schemas

Row = dict[str, str]

# Item descriptions run long and CSV fields have a default cap.
csv.field_size_limit(10_000_000)


def _root() -> Path:
    """Repo root, resolved from this file's location.

    Overridable with BASTILLE_DATA_ROOT, which the tests use to run against a
    scratch directory instead of real data.
    """
    override = os.environ.get("BASTILLE_DATA_ROOT")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2]


def table_path(table: str, engagement: str | None = None) -> Path:
    """Where a table lives on disk.

    Master tables are shared across every engagement. Staging tables are
    scoped to one engagement so a bad run never touches another client.
    """
    cols = schemas.columns(table)  # raises on unknown table
    del cols
    base = _root() / "data"
    if table in schemas.MASTER_TABLES:
        return base / "master" / f"{table}.csv"
    if not engagement:
        raise ValueError(f"table {table!r} is per-engagement; pass engagement=")
    return base / "staging" / engagement / f"{table}.csv"


def ensure_table(table: str, engagement: str | None = None) -> Path:
    """Create the file with a header row if it does not exist yet."""
    path = table_path(table, engagement)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with path.open("w", newline="", encoding="utf-8") as fh:
            csv.DictWriter(fh, fieldnames=schemas.columns(table)).writeheader()
    return path


def read_table(table: str, engagement: str | None = None) -> list[Row]:
    """Every row as a dict of strings. Missing file reads as empty."""
    path = table_path(table, engagement)
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8") as fh:
        return [{k: (v if v is not None else "") for k, v in r.items()} for r in csv.DictReader(fh)]


def iter_table(table: str, engagement: str | None = None) -> Iterator[Row]:
    """Streaming read, for tables too large to hold in memory."""
    path = table_path(table, engagement)
    if not path.exists():
        return
    with path.open("r", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            yield {k: (v if v is not None else "") for k, v in row.items()}


def write_table(table: str, rows: Iterable[Row], engagement: str | None = None) -> Path:
    """Replace a table wholesale. Atomic: temp file, then rename.

    Unknown keys raise rather than being dropped, so a schema drift shows up
    immediately instead of as silently missing data three stages later.
    """
    cols = schemas.columns(table)
    path = table_path(table, engagement)
    path.parent.mkdir(parents=True, exist_ok=True)

    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="raise")
            writer.writeheader()
            for row in rows:
                writer.writerow({c: _stringify(row.get(c, "")) for c in cols})
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return path


def append_row(table: str, row: Row, engagement: str | None = None) -> Path:
    """Add one row. Used for review_decisions, which is append-only by
    invariant #4 so that every human call stays on the record."""
    cols = schemas.columns(table)
    path = ensure_table(table, engagement)
    with path.open("a", newline="", encoding="utf-8") as fh:
        csv.DictWriter(fh, fieldnames=cols).writerow(
            {c: _stringify(row.get(c, "")) for c in cols}
        )
    return path


def upsert_rows(table: str, rows: Iterable[Row], key: str, engagement: str | None = None) -> Path:
    """Merge rows into a table on a key column, last write wins.

    This is what makes stages idempotent: rerunning a stage overwrites its own
    prior output rather than appending a duplicate set.
    """
    existing = {r[key]: r for r in read_table(table, engagement)}
    for row in rows:
        existing[str(row[key])] = row
    return write_table(table, existing.values(), engagement)


def _stringify(value: object) -> str:
    """Everything on disk is a string. None becomes empty, not the text
    'None', which would otherwise read back as a real value."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)
