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

_CELL_REF_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


def _local_tag(tag: str) -> str:
    idx = tag.rfind("}")
    return tag if idx < 0 else tag[idx + 1 :]


def _col_index(letters: str) -> int:
    col = 0
    for ch in letters.upper():
        col = col * 26 + (ord(ch) - ord("A") + 1)
    return col


def check_active_bounds(
    source: Path | bytes,
    *,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_cols: int = DEFAULT_MAX_COLS,
) -> None:
    """Raises ``ValueError`` when any worksheet contains a non-empty cell past ``max_rows`` or
    ``max_cols``, without expanding empty styled cells or declared ``<dimension>`` ranges."""
    raw: Path | io.BytesIO = source if isinstance(source, Path) else io.BytesIO(source)
    with zipfile.ZipFile(raw, "r") as zf:
        sheet_names = sorted(
            name
            for name in zf.namelist()
            if name.startswith("xl/worksheets/") and name.endswith(".xml")
        )
        for sheet_name in sheet_names:
            xml_bytes = zf.read(sheet_name)
            upper_head = xml_bytes[:4096].upper()
            if b"<!ENTITY" in upper_head or b"<!DOCTYPE" in upper_head:
                raise ValueError(f"{sheet_name} contains disallowed XML DTD declarations")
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
) -> tuple[Page, ...]:
    check_active_bounds(path, max_rows=max_rows, max_cols=max_cols)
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
