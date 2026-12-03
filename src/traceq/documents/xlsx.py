"""Spreadsheet ingest with openpyxl: page n is sheet n.

A sheet's text is its rows in order, one row per line, each row's non-empty cell values
joined by a space; the rows are also kept as the sheet's one table, with an empty string
for an empty cell so columns stay aligned. Cell values are read as stored (the corpus writes
values, not formulas).

Active cell coordinates are checked against ``max_rows`` and ``max_cols`` before reading, and
declared ``<dimension>`` tags are reset so malformed ``XFD1048576`` headers never iterate
millions of empty cells.
"""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from openpyxl import load_workbook

from traceq.documents.pages import Page, Row, Table

XLSX_VERSION = "openpyxl-1"
"""Part of the ingest cache key: bump it when a change alters the page text."""
ENGINE = "openpyxl"
DEFAULT_MAX_ROWS = 5000
DEFAULT_MAX_COLS = 100
DEFAULT_MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_SCALED_UNCOMPRESSED_BYTES = 250 * 1024 * 1024
DEFAULT_MAX_ZIP_RATIO = 100.0
_STREAM_CHUNK_BYTES = 64 * 1024

_CELL_REF_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


def format_mb(size_bytes: int) -> str:
    """Formats a byte limit in MiB without ``0 MB`` truncation for sub-1 MB caps."""
    if size_bytes <= 0:
        return "0"
    mib = 1024 * 1024
    if size_bytes % mib == 0:
        return str(size_bytes // mib)
    mb = size_bytes / mib
    if mb < 0.01:
        return "<0.01"
    return f"{mb:.2f}".rstrip("0").rstrip(".")


def xlsx_max_uncompressed_bytes(max_xlsx_bytes: int) -> int:
    """Scaled uncompressed XML budget matching ``max_xlsx_bytes`` (min 50 MB, max 250 MB)."""
    return max(
        DEFAULT_MAX_UNCOMPRESSED_BYTES,
        min(max_xlsx_bytes * 5, MAX_SCALED_UNCOMPRESSED_BYTES),
    )


def read_bounded_zip_entry(
    zf: zipfile.ZipFile,
    info_or_name: zipfile.ZipInfo | str,
    remaining_budget_bytes: int,
    *,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    compressed_archive_bytes: int | None = None,
    already_decompressed_bytes: int = 0,
    max_zip_ratio: float = DEFAULT_MAX_ZIP_RATIO,
) -> bytes:
    """Streams a ZIP entry in 64 KiB chunks without trusting ``ZipInfo.file_size``, raising
    ``ValueError`` immediately if the uncompressed budget or compression-ratio cap is exceeded."""
    chunks: list[bytes] = []
    entry_bytes = 0
    with zf.open(info_or_name, "r") as stream:
        while True:
            chunk = stream.read(_STREAM_CHUNK_BYTES)
            if not chunk:
                break
            entry_bytes += len(chunk)
            if entry_bytes > remaining_budget_bytes:
                mb_label = format_mb(max_uncompressed_bytes)
                raise ValueError(
                    f"the spreadsheet expands to more than {mb_label} MB uncompressed; "
                    f"the safety cap is {mb_label} MB"
                )
            if compressed_archive_bytes is not None and compressed_archive_bytes > 0:
                total_so_far = already_decompressed_bytes + entry_bytes
                if (
                    total_so_far > 65_536
                    and (total_so_far / compressed_archive_bytes) > max_zip_ratio
                ):
                    raise ValueError(
                        f"the spreadsheet's compression ratio exceeds the {max_zip_ratio:.0f}x "
                        "zip-bomb safety cap"
                    )
            chunks.append(chunk)
    return b"".join(chunks)


def _decode_xml_prolog(xml_bytes: bytes) -> str:
    """Decodes raw XML bytes using BOM or UTF-16/UTF-32 null-byte detection for prolog checks."""
    if xml_bytes.startswith(b"\xff\xfe\x00\x00"):
        return xml_bytes[4:].decode("utf-32-le", errors="replace")
    if xml_bytes.startswith(b"\x00\x00\xfe\xff"):
        return xml_bytes[4:].decode("utf-32-be", errors="replace")
    if xml_bytes.startswith(b"\xff\xfe"):
        return xml_bytes[2:].decode("utf-16-le", errors="replace")
    if xml_bytes.startswith(b"\xfe\xff"):
        return xml_bytes[2:].decode("utf-16-be", errors="replace")
    if xml_bytes.startswith(b"\xef\xbb\xbf"):
        return xml_bytes[3:].decode("utf-8", errors="replace")
    head = xml_bytes[:64]
    if b"<\x00" in head:
        return xml_bytes.decode("utf-16-le", errors="replace")
    if b"\x00<" in head:
        return xml_bytes.decode("utf-16-be", errors="replace")
    return xml_bytes.decode("utf-8", errors="replace")


def check_xml_prolog_no_dtd(xml_bytes: bytes, *, context: str) -> None:
    """Scans the XML prolog past comments, whitespace, and processing instructions up to the root
    element start, raising ``ValueError`` if ``<!DOCTYPE`` or ``<!ENTITY`` is present."""
    text = _decode_xml_prolog(xml_bytes)
    pos = 0
    length = len(text)
    while pos < length:
        lt = text.find("<", pos)
        if lt < 0:
            break
        if text.startswith("<!--", lt):
            end = text.find("-->", lt + 4)
            if end < 0:
                break
            pos = end + 3
            continue
        if text.startswith("<?", lt):
            end = text.find("?>", lt + 2)
            if end < 0:
                break
            pos = end + 2
            continue
        if text.startswith("<!", lt):
            head_upper = text[lt : lt + 16].upper()
            if head_upper.startswith("<!DOCTYPE") or head_upper.startswith("<!ENTITY"):
                raise ValueError(f"{context} contains disallowed XML DTD declarations")
            end = text.find(">", lt + 2)
            if end < 0:
                break
            pos = end + 1
            continue
        break


def _local_tag(tag: str) -> str:
    idx = tag.rfind("}")
    return tag if idx < 0 else tag[idx + 1 :]


def _col_index(letters: str) -> int:
    col = 0
    for ch in letters.upper():
        col = col * 26 + (ord(ch) - ord("A") + 1)
    return col


def _resolve_worksheet_entries(
    zf: zipfile.ZipFile,
    *,
    max_uncompressed_bytes: int,
    compressed_bytes: int,
    max_zip_ratio: float,
) -> list[str]:
    """Resolves worksheet ZIP entry names from ``xl/_rels/workbook.xml.rels`` plus any
    ``xl/worksheets/*.xml`` fallback (case-insensitive)."""
    names_by_lower = {name.lower(): name for name in zf.namelist()}
    found: set[str] = {
        orig
        for lower, orig in names_by_lower.items()
        if lower.startswith("xl/worksheets/") and lower.endswith(".xml")
    }
    rels_name = names_by_lower.get("xl/_rels/workbook.xml.rels")
    if rels_name is not None:
        rels_bytes = read_bounded_zip_entry(
            zf,
            rels_name,
            max_uncompressed_bytes,
            max_uncompressed_bytes=max_uncompressed_bytes,
            compressed_archive_bytes=compressed_bytes,
            already_decompressed_bytes=0,
            max_zip_ratio=max_zip_ratio,
        )
        check_xml_prolog_no_dtd(rels_bytes, context=rels_name)
        root = ET.fromstring(rels_bytes)
        for elem in root.iter():
            if _local_tag(elem.tag) != "Relationship":
                continue
            rel_type = elem.attrib.get("Type", "")
            target = elem.attrib.get("Target", "").strip()
            if not target or not rel_type.lower().endswith("/worksheet"):
                continue
            normalized = target.lstrip("/")
            if not normalized.lower().startswith("xl/"):
                normalized = f"xl/{normalized}"
            matched = names_by_lower.get(normalized.lower())
            if matched is not None:
                found.add(matched)
    return sorted(found)


def check_active_bounds(
    source: Path | bytes,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_cols: int = DEFAULT_MAX_COLS,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    max_zip_ratio: float = DEFAULT_MAX_ZIP_RATIO,
) -> None:
    """Raises ``ValueError`` when any worksheet contains a non-empty cell past ``max_rows`` or
    ``max_cols``, without expanding empty styled cells or declared ``<dimension>`` ranges."""
    compressed_bytes = len(source) if isinstance(source, bytes) else source.stat().st_size
    raw: Path | io.BytesIO = source if isinstance(source, Path) else io.BytesIO(source)
    with zipfile.ZipFile(raw, "r") as zf:
        sheet_names = _resolve_worksheet_entries(
            zf,
            max_uncompressed_bytes=max_uncompressed_bytes,
            compressed_bytes=compressed_bytes,
            max_zip_ratio=max_zip_ratio,
        )
        already_decompressed = 0
        remaining_budget = max_uncompressed_bytes
        for sheet_name in sheet_names:
            xml_bytes = read_bounded_zip_entry(
                zf,
                sheet_name,
                remaining_budget,
                max_uncompressed_bytes=max_uncompressed_bytes,
                compressed_archive_bytes=compressed_bytes,
                already_decompressed_bytes=already_decompressed,
                max_zip_ratio=max_zip_ratio,
            )
            already_decompressed += len(xml_bytes)
            remaining_budget -= len(xml_bytes)
            check_xml_prolog_no_dtd(xml_bytes, context=sheet_name)
            current_row = 0
            current_col = 0
            in_cell = False
            cell_row = 0
            cell_col = 0
            has_value = False
            for ev, elem in ET.iterparse(io.BytesIO(xml_bytes), events=("start", "end")):
                local = _local_tag(elem.tag)
                if ev == "start":
                    if local == "row":
                        r_attr = elem.attrib.get("r")
                        current_row = (
                            int(r_attr)
                            if (r_attr is not None and r_attr.isdigit())
                            else current_row + 1
                        )
                        current_col = 0
                    elif local == "c":
                        in_cell = True
                        has_value = False
                        ref = elem.attrib.get("r", "")
                        match = _CELL_REF_RE.match(ref)
                        if match is not None:
                            cell_col = _col_index(match.group(1))
                            cell_row = int(match.group(2))
                        else:
                            current_col += 1
                            cell_col = current_col
                            cell_row = current_row
                else:
                    if in_cell and local in ("v", "t"):
                        if elem.text is not None and elem.text != "":
                            has_value = True
                        elem.clear()
                    elif local == "c":
                        in_cell = False
                        if has_value:
                            if cell_row > max_rows:
                                raise ValueError(
                                    f"worksheet has data at row {cell_row}; the cap is {max_rows}"
                                )
                            if cell_col > max_cols:
                                raise ValueError(
                                    f"worksheet has data at column {cell_col}; "
                                    f"the cap is {max_cols}"
                                )
                        elem.clear()
                    elif local == "row":
                        elem.clear()


def read_xlsx(
    path: Path,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_cols: int = DEFAULT_MAX_COLS,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
) -> tuple[Page, ...]:
    check_active_bounds(
        path,
        max_rows=max_rows,
        max_cols=max_cols,
        max_uncompressed_bytes=max_uncompressed_bytes,
    )
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        pages: list[Page] = []
        for n, ws in enumerate(wb.worksheets, 1):
            ws.reset_dimensions()
            rows: list[Row] = []
            for values in ws.iter_rows(max_row=max_rows, max_col=max_cols, values_only=True):
                cells = ["" if v is None else " ".join(str(v).split()) for v in values]
                while cells and not cells[-1]:
                    cells.pop()
                if cells:
                    rows.append(tuple(cells))
            text = "\n".join(" ".join(c for c in row if c) for row in rows)
            pages.append(Page(n, text, (Table(tuple(rows)),) if rows else ()))
        return tuple(pages)
    finally:
        wb.close()
