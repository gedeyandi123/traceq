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

import codecs
import io
import posixpath
import re
import xml.etree.ElementTree as ET
import xml.parsers.expat as expat
import zipfile
from collections.abc import Iterator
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
MAX_STYLES_XML_BYTES = 32 * 1024 * 1024
MAX_METADATA_XML_BYTES = 8 * 1024 * 1024
DEFAULT_MAX_ZIP_RATIO = 100.0
_STREAM_CHUNK_BYTES = 64 * 1024
_MAX_COL_LETTERS = 7
_MAX_ROW_DIGITS = 12

_CELL_REF_RE = re.compile(r"^([A-Za-z]+)([0-9]+)$")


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


def stream_bounded_zip_entry(
    zf: zipfile.ZipFile,
    info_or_name: zipfile.ZipInfo | str,
    remaining_budget_bytes: int,
    *,
    max_uncompressed_bytes: int = DEFAULT_MAX_UNCOMPRESSED_BYTES,
    compressed_archive_bytes: int | None = None,
    already_decompressed_bytes: int = 0,
    max_zip_ratio: float = DEFAULT_MAX_ZIP_RATIO,
) -> Iterator[bytes]:
    """Streams a ZIP entry in 64 KiB chunks without trusting ``ZipInfo.file_size``, raising
    ``ValueError`` immediately if the uncompressed budget or compression-ratio cap is exceeded."""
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
            yield chunk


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
    """Reads a bounded ZIP entry into memory without trusting ``ZipInfo.file_size``."""
    return b"".join(
        stream_bounded_zip_entry(
            zf,
            info_or_name,
            remaining_budget_bytes,
            max_uncompressed_bytes=max_uncompressed_bytes,
            compressed_archive_bytes=compressed_archive_bytes,
            already_decompressed_bytes=already_decompressed_bytes,
            max_zip_ratio=max_zip_ratio,
        )
    )


class _PrologDone(Exception):
    """Internal sentinel used to stop expat parsing as soon as the root element starts."""


class XmlPrologChecker:
    """Streaming, O(1)-memory XML prolog validator powered by ``xml.parsers.expat``.

    Supports UTF-8, UTF-16-LE/BE (BOM or un-BOM'd), and UTF-32-LE/BE (BOM or un-BOM'd),
    stops immediately upon entering the root element, and fails closed on DTD/entity
    declarations or unreadable/unsupported encodings.
    """

    def __init__(self, *, context: str) -> None:
        self._context = context
        self.done = False
        self._buf = bytearray()
        self._parser: expat.XMLParserType | None = None
        self._decoder: codecs.IncrementalDecoder | None = None

    def _forbid_dtd(self, *_args: object) -> None:
        raise ValueError(f"{self._context} contains disallowed XML DTD declarations")

    def _forbid_external_entity(self, *_args: object) -> int:
        return 0

    def _stop_at_root(self, *_args: object) -> None:
        raise _PrologDone()

    def _init_parser(self, head: bytes) -> bytes:
        transcode_enc: str | None = None
        parser_enc: str | None = None
        skip = 0
        if head.startswith(b"\xff\xfe\x00\x00"):
            transcode_enc, skip = "utf-32-le", 4
        elif head.startswith(b"\x00\x00\xfe\xff"):
            transcode_enc, skip = "utf-32-be", 4
        elif head.startswith(b"\xff\xfe"):
            transcode_enc, skip = "utf-16-le", 2
        elif head.startswith(b"\xfe\xff"):
            transcode_enc, skip = "utf-16-be", 2
        elif head.startswith(b"\xef\xbb\xbf"):
            parser_enc, skip = "utf-8", 3
        elif (
            len(head) >= 4
            and head[0] in (0x20, 0x09, 0x0A, 0x0D, 0x3C)
            and head[1:4] == b"\x00\x00\x00"
        ):
            transcode_enc = "utf-32-le"
        elif (
            len(head) >= 4
            and head[0:3] == b"\x00\x00\x00"
            and head[3] in (0x20, 0x09, 0x0A, 0x0D, 0x3C)
        ):
            transcode_enc = "utf-32-be"
        elif len(head) >= 4 and head[0] != 0 and head[1] == 0 and head[2] != 0 and head[3] == 0:
            transcode_enc = "utf-16-le"
        elif len(head) >= 4 and head[0] == 0 and head[1] != 0 and head[2] == 0 and head[3] != 0:
            transcode_enc = "utf-16-be"

        if transcode_enc is not None:
            self._decoder = codecs.getincrementaldecoder(transcode_enc)("strict")
            parser = expat.ParserCreate("utf-8")
        elif parser_enc is not None:
            parser = expat.ParserCreate(parser_enc)
        else:
            parser = expat.ParserCreate()

        parser.StartDoctypeDeclHandler = self._forbid_dtd
        parser.EntityDeclHandler = self._forbid_dtd
        parser.UnparsedEntityDeclHandler = self._forbid_dtd
        parser.ExternalEntityRefHandler = self._forbid_external_entity
        parser.StartElementHandler = self._stop_at_root
        self._parser = parser
        return head[skip:]

    def _parse(self, data: bytes, *, is_final: bool) -> None:
        assert self._parser is not None
        if self._decoder is not None:
            try:
                text = self._decoder.decode(data, final=is_final)
            except UnicodeDecodeError as exc:
                raise ValueError(f"{self._context} contains unreadable or disallowed XML") from exc
            payload = text.encode("utf-8")
        else:
            payload = data
        try:
            self._parser.Parse(payload, is_final)
        except _PrologDone:
            self.done = True
        except expat.ExpatError as exc:
            raise ValueError(f"{self._context} contains unreadable or disallowed XML") from exc

    def feed(self, chunk: bytes) -> bool:
        if self.done or not chunk:
            return self.done
        if self._parser is None:
            self._buf.extend(chunk)
            if len(self._buf) < 4:
                return False
            initial = self._init_parser(bytes(self._buf))
            self._buf.clear()
            self._parse(initial, is_final=False)
            return self.done
        self._parse(chunk, is_final=False)
        return self.done

    def finish(self) -> None:
        if self.done:
            return
        if self._parser is None:
            if not self._buf:
                raise ValueError(f"{self._context} contains unreadable or disallowed XML")
            initial = self._init_parser(bytes(self._buf))
            self._buf.clear()
            self._parse(initial, is_final=True)
            return
        self._parse(b"", is_final=True)


def check_xml_prolog_no_dtd(xml_bytes: bytes, *, context: str) -> None:
    """Validates the XML prolog up to the root element start, raising ``ValueError`` on DTD
    declarations or unreadable/unsupported encodings without allocating a full-file string."""
    checker = XmlPrologChecker(context=context)
    for pos in range(0, len(xml_bytes), _STREAM_CHUNK_BYTES):
        if checker.feed(xml_bytes[pos : pos + _STREAM_CHUNK_BYTES]):
            return
    checker.finish()


def _local_tag(tag: str) -> str:
    idx = tag.rfind("}")
    return tag if idx < 0 else tag[idx + 1 :]


def _col_index(letters: str) -> int:
    if not letters or len(letters) > _MAX_COL_LETTERS or not letters.isascii():
        raise ValueError("worksheet cell reference column is out of bounds")
    col = 0
    for ch in letters.upper():
        col = col * 26 + (ord(ch) - ord("A") + 1)
    return col


def _read_metadata_entry(
    zf: zipfile.ZipFile,
    entry_name: str,
    *,
    remaining_budget: int,
    max_uncompressed_bytes: int,
    compressed_bytes: int,
    already_decompressed: int,
    max_zip_ratio: float,
    entry_cap: int,
) -> tuple[bytes, int, int]:
    cap = min(remaining_budget, entry_cap)
    chunks: list[bytes] = []
    entry_size = 0
    for chunk in stream_bounded_zip_entry(
        zf,
        entry_name,
        remaining_budget,
        max_uncompressed_bytes=max_uncompressed_bytes,
        compressed_archive_bytes=compressed_bytes,
        already_decompressed_bytes=already_decompressed,
        max_zip_ratio=max_zip_ratio,
    ):
        entry_size += len(chunk)
        if entry_size > cap:
            raise ValueError(
                f"the spreadsheet metadata entry '{entry_name}' exceeds the safety cap"
            )
        chunks.append(chunk)
    raw = b"".join(chunks)
    check_xml_prolog_no_dtd(raw, context=entry_name)
    return raw, already_decompressed + entry_size, remaining_budget - entry_size


def _resolve_worksheet_entries(
    zf: zipfile.ZipFile,
    *,
    max_uncompressed_bytes: int,
    compressed_bytes: int,
    max_zip_ratio: float,
) -> tuple[list[str], int, int]:
    """Resolves worksheet ZIP entry names from ``[Content_Types].xml``, workbook ``.rels``,
    and any ``xl/worksheets/*.xml`` fallback (case-insensitive, preserving duplicate cases)."""
    names_by_lower: dict[str, list[str]] = {}
    for name in zf.namelist():
        names_by_lower.setdefault(name.lower(), []).append(name)

    found: set[str] = set()
    for lower, orig_list in names_by_lower.items():
        if lower.startswith("xl/worksheets/") and lower.endswith(".xml"):
            found.update(orig_list)

    already_decompressed = 0
    remaining_budget = max_uncompressed_bytes

    workbook_parts: list[str] = ["xl/workbook.xml"]
    for ct_name in names_by_lower.get("[content_types].xml", ()):
        ct_bytes, already_decompressed, remaining_budget = _read_metadata_entry(
            zf,
            ct_name,
            remaining_budget=remaining_budget,
            max_uncompressed_bytes=max_uncompressed_bytes,
            compressed_bytes=compressed_bytes,
            already_decompressed=already_decompressed,
            max_zip_ratio=max_zip_ratio,
            entry_cap=MAX_METADATA_XML_BYTES,
        )
        ct_root = ET.fromstring(ct_bytes)
        for elem in ct_root.iter():
            if _local_tag(elem.tag) != "Override":
                continue
            ctype = elem.attrib.get("ContentType", "").strip().lower()
            part_name = elem.attrib.get("PartName", "").strip().replace("\\", "/").lstrip("/")
            if not part_name:
                continue
            if "spreadsheetml." in ctype and ctype.endswith(".main+xml"):
                norm_part = posixpath.normpath(part_name)
                if (
                    norm_part not in ("", ".", "..")
                    and not norm_part.startswith("../")
                    and norm_part not in workbook_parts
                ):
                    workbook_parts.append(norm_part)

    seen_rels: set[str] = set()
    for wb_part in workbook_parts:
        wb_dir, wb_base = posixpath.split(wb_part)
        rels_rel = f"_rels/{wb_base}.rels"
        rels_path = posixpath.join(wb_dir, rels_rel) if wb_dir else rels_rel
        for rels_name in names_by_lower.get(rels_path.lower(), ()):
            if rels_name in seen_rels:
                continue
            seen_rels.add(rels_name)
            rels_bytes, already_decompressed, remaining_budget = _read_metadata_entry(
                zf,
                rels_name,
                remaining_budget=remaining_budget,
                max_uncompressed_bytes=max_uncompressed_bytes,
                compressed_bytes=compressed_bytes,
                already_decompressed=already_decompressed,
                max_zip_ratio=max_zip_ratio,
                entry_cap=MAX_METADATA_XML_BYTES,
            )
            root = ET.fromstring(rels_bytes)
            for elem in root.iter():
                if _local_tag(elem.tag) != "Relationship":
                    continue
                rel_type = elem.attrib.get("Type", "")
                target = elem.attrib.get("Target", "").strip()
                if not target or not rel_type.lower().endswith("/worksheet"):
                    continue
                if elem.attrib.get("TargetMode", "").strip().lower() == "external":
                    raise ValueError("worksheet relationship must not use external target mode")
                target_norm = target.replace("\\", "/")
                if target_norm.startswith("/"):
                    norm = posixpath.normpath(target_norm.lstrip("/"))
                else:
                    norm = posixpath.normpath(posixpath.join(wb_dir, target_norm))
                if norm in ("", ".", "..") or norm.startswith("../"):
                    raise ValueError("worksheet relationship target escapes the archive")
                found.update(names_by_lower.get(norm.lower(), ()))

    for styles_name in names_by_lower.get("xl/styles.xml", ()):
        _, already_decompressed, remaining_budget = _read_metadata_entry(
            zf,
            styles_name,
            remaining_budget=remaining_budget,
            max_uncompressed_bytes=max_uncompressed_bytes,
            compressed_bytes=compressed_bytes,
            already_decompressed=already_decompressed,
            max_zip_ratio=max_zip_ratio,
            entry_cap=MAX_STYLES_XML_BYTES,
        )

    return sorted(found), already_decompressed, remaining_budget


class _BoundedPrologCheckedStream:
    """File-like streaming reader that enforces ZIP bounds and XML prolog DTD checks per chunk."""

    def __init__(self, chunks: Iterator[bytes], *, context: str) -> None:
        self._chunks = chunks
        self._checker = XmlPrologChecker(context=context)
        self._buf = bytearray()
        self._eof = False
        self.bytes_read = 0

    def _fill_next(self) -> bool:
        if self._eof:
            return False
        try:
            chunk = next(self._chunks)
        except StopIteration:
            self._eof = True
            self._checker.finish()
            return False
        self.bytes_read += len(chunk)
        if not self._checker.done:
            self._checker.feed(chunk)
        self._buf.extend(chunk)
        return True

    def read(self, size: int = -1) -> bytes:
        if size == 0:
            return b""
        if size < 0:
            while self._fill_next():
                pass
            out = bytes(self._buf)
            self._buf.clear()
            return out
        while len(self._buf) < size and self._fill_next():
            pass
        out = bytes(self._buf[:size])
        del self._buf[:size]
        return out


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
        sheet_names, already_decompressed, remaining_budget = _resolve_worksheet_entries(
            zf,
            max_uncompressed_bytes=max_uncompressed_bytes,
            compressed_bytes=compressed_bytes,
            max_zip_ratio=max_zip_ratio,
        )
        for sheet_name in sheet_names:
            stream = _BoundedPrologCheckedStream(
                stream_bounded_zip_entry(
                    zf,
                    sheet_name,
                    remaining_budget,
                    max_uncompressed_bytes=max_uncompressed_bytes,
                    compressed_archive_bytes=compressed_bytes,
                    already_decompressed_bytes=already_decompressed,
                    max_zip_ratio=max_zip_ratio,
                ),
                context=sheet_name,
            )
            current_row = 0
            current_col = 0
            in_cell = False
            cell_row = 0
            cell_col = 0
            has_value = False
            sheet_data_elem: ET.Element | None = None
            for ev, elem in ET.iterparse(stream, events=("start", "end")):
                local = _local_tag(elem.tag)
                if ev == "start":
                    if local == "sheetData":
                        sheet_data_elem = elem
                    elif local == "row":
                        r_attr = elem.attrib.get("r")
                        if r_attr is not None and r_attr.isascii() and r_attr.isdigit():
                            if len(r_attr) > _MAX_ROW_DIGITS:
                                raise ValueError("worksheet row reference is out of bounds")
                            current_row = int(r_attr)
                        else:
                            current_row += 1
                        current_col = 0
                    elif local == "c":
                        in_cell = True
                        has_value = False
                        ref = elem.attrib.get("r", "")
                        match = _CELL_REF_RE.match(ref)
                        if match is not None:
                            cell_col = _col_index(match.group(1))
                            row_digits = match.group(2)
                            if len(row_digits) > _MAX_ROW_DIGITS:
                                raise ValueError("worksheet cell reference row is out of bounds")
                            cell_row = int(row_digits)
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
                        if sheet_data_elem is not None:
                            sheet_data_elem.clear()
            already_decompressed += stream.bytes_read
            remaining_budget -= stream.bytes_read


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
