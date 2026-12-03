"""What a file must be to be accepted as an uploaded Protocol Draft or Vault reference document.

PDF checks run in order from cheapest to most expensive: size cap, explicit ``.docx`` refusal,
PDF signature (``%PDF-``), page count (via pdfium, refusing damaged or encrypted files), and
page MediaBox dimensions before any page is decoded.

Spreadsheet (``.xlsx``) checks enforce size cap, explicit ``.docx`` refusal, encrypted OOXML
refusal, ZIP signature, uncompressed XML byte and compression-ratio caps, ``xl/workbook.xml``
presence, worksheet count cap, and active row/column bounds.

Files are named by their SHA-256, never by what their sender called them.
"""

from __future__ import annotations

import hashlib
import importlib
import io
import zipfile
from dataclasses import dataclass
from typing import Any, Literal

from openpyxl import load_workbook

from traceq.documents.xlsx import (
    DEFAULT_MAX_COLS,
    DEFAULT_MAX_ROWS,
    MAX_METADATA_XML_BYTES,
    MAX_STYLES_XML_BYTES,
    XmlPrologChecker,
    check_active_bounds,
    format_mb,
    stream_bounded_zip_entry,
    xlsx_max_uncompressed_bytes,
)

SIGNATURE = b"%PDF-"
ZIP_SIGNATURE = b"PK\x03\x04"
OLE2_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
DEFAULT_MAX_BYTES = 10 * 1024 * 1024
DEFAULT_MAX_PAGES = 40
DEFAULT_MAX_PAGE_POINTS = 3600.0
"""Longest side of a page, in points (1/72 in): 50 in, past A0 (3370 pt)."""
DEFAULT_MAX_RENDER_PIXELS = 400_000_000
"""Pixels all pages together may render to at ``RENDER_DPI``: about 100 A4 pages."""
SCAN_MAX_RENDER_PIXELS = DEFAULT_MAX_RENDER_PIXELS
MAX_SCALED_RENDER_PIXELS = 1_200_000_000
RENDER_PIXELS_PER_PAGE = 4_000_000
RENDER_DPI = 200
DEFAULT_MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
DEFAULT_MAX_ZIP_RATIO = 100.0
DEFAULT_MAX_ZIP_ENTRIES = 1000
DEFAULT_MAX_SHEETS = 20
MIN_BORN_DIGITAL_CHARS = 32
_MAX_STYLES_XML_BYTES = MAX_STYLES_XML_BYTES
_MAX_METADATA_XML_BYTES = MAX_METADATA_XML_BYTES


def scaled_render_pixels(max_pages: int, *, scan: bool = False) -> int:
    """Computes total render pixel budget: scans stay capped at ``400_000_000`` px, while
    born-digital PDFs scale up to ``1_200_000_000`` px for >100-page limits."""
    if scan:
        return SCAN_MAX_RENDER_PIXELS
    return min(
        MAX_SCALED_RENDER_PIXELS,
        max(DEFAULT_MAX_RENDER_PIXELS, max_pages * RENDER_PIXELS_PER_PAGE),
    )


DOCX_REFUSED_MESSAGE = (
    "Word (.docx) files are not accepted because pagination varies across viewers; "
    "export the document to PDF first so page citations remain deterministic"
)
_DOCX_CONTENT_TYPES = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/msword",
    }
)
type PdfKind = Literal["born_digital", "scan"]


class Refused(ValueError):
    """The upload is not accepted; the message says why and is safe to show."""


class TooLarge(Refused):
    """The body passes the size cap."""


@dataclass(frozen=True)
class Checked:
    sha256: str
    size_bytes: int
    pages: int


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check_not_docx(
    data: bytes = b"",
    *,
    filename: str | None = None,
    content_type: str | None = None,
    max_zip_entries: int = DEFAULT_MAX_ZIP_ENTRIES,
) -> None:
    """Raises ``Refused`` with PDF export guidance when metadata or ZIP entries indicate Word."""
    if filename is not None:
        lower_name = filename.strip().lower()
        if lower_name.endswith((".docx", ".doc")):
            raise Refused(DOCX_REFUSED_MESSAGE)
    if content_type is not None:
        media_type = content_type.split(";", 1)[0].strip().lower()
        if media_type in _DOCX_CONTENT_TYPES:
            raise Refused(DOCX_REFUSED_MESSAGE)
    if data.startswith(ZIP_SIGNATURE):
        try:
            with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
                infolist = zf.infolist()
                if len(infolist) > max_zip_entries:
                    raise Refused(
                        f"the archive has {len(infolist)} entries; the cap is {max_zip_entries}"
                    )
                names = {info.filename.lower() for info in infolist}
        except zipfile.BadZipFile:
            return
        if "word/document.xml" in names:
            raise Refused(DOCX_REFUSED_MESSAGE)


def _open(data: bytes) -> Any:
    pdfium: Any = importlib.import_module("pypdfium2")  # ships no type information
    try:
        return pdfium.PdfDocument(data)
    except Exception as e:  # pdfium raises its own error types for every unreadable file
        raise Refused("the file is not a PDF that can be read (damaged or protected)") from e


def page_count(data: bytes) -> int:
    """Pages of a PDF; ``Refused`` for bytes pdfium cannot read (damaged, encrypted)."""
    document = _open(data)
    try:
        return len(document)
    finally:
        document.close()


def _check_page_sizes_pixels(
    data: bytes,
    *,
    max_page_points: float = DEFAULT_MAX_PAGE_POINTS,
    max_render_pixels: int = DEFAULT_MAX_RENDER_PIXELS,
) -> float:
    """``Refused`` when a page is larger than ``max_page_points`` on a side, or the pages
    together would render to more than ``max_render_pixels``. Only the page boxes are read;
    no page content is decoded."""
    document = _open(data)
    try:
        scale = RENDER_DPI / 72
        pixels = 0.0
        for index in range(len(document)):
            try:
                width, height = document.get_page_size(index)
            except Exception as e:
                raise Refused(f"page {index + 1} has no readable size") from e
            if not (0 < width <= max_page_points and 0 < height <= max_page_points):
                raise Refused(
                    f"page {index + 1} is {width:.0f} x {height:.0f} points; "
                    f"the cap is {max_page_points:.0f} on a side"
                )
            pixels += width * scale * height * scale
            if pixels > max_render_pixels:
                raise Refused(
                    f"the pages are too large together (more than {max_render_pixels:,} "
                    f"pixels to read at {RENDER_DPI} dpi)"
                )
        return pixels
    finally:
        document.close()


def check_page_sizes(
    data: bytes,
    *,
    max_page_points: float = DEFAULT_MAX_PAGE_POINTS,
    max_render_pixels: int = DEFAULT_MAX_RENDER_PIXELS,
) -> None:
    """``Refused`` when a page is larger than ``max_page_points`` on a side, or the pages
    together would render to more than ``max_render_pixels``. Only the page boxes are read;
    no page content is decoded."""
    _check_page_sizes_pixels(
        data,
        max_page_points=max_page_points,
        max_render_pixels=max_render_pixels,
    )


def _check_pdf_with_pixels(
    data: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_page_points: float = DEFAULT_MAX_PAGE_POINTS,
    max_render_pixels: int | None = None,
) -> tuple[Checked, float]:
    if not data:
        raise Refused("the file is empty")
    if len(data) > max_bytes:
        raise TooLarge(f"the file passes the size cap of {format_mb(max_bytes)} MB")
    if data.startswith(ZIP_SIGNATURE):
        check_not_docx(data)
    if not data.startswith(SIGNATURE):
        raise Refused("the file is not a PDF (it does not start with the PDF signature)")
    pages = page_count(data)
    if pages < 1:
        raise Refused("the PDF has no pages")
    if pages > max_pages:
        raise Refused(f"the PDF has {pages} pages; the cap is {max_pages}")
    eff_pixels = scaled_render_pixels(max_pages) if max_render_pixels is None else max_render_pixels
    total_pixels = _check_page_sizes_pixels(
        data,
        max_page_points=max_page_points,
        max_render_pixels=eff_pixels,
    )
    return Checked(sha256=sha256_of(data), size_bytes=len(data), pages=pages), total_pixels


def check_pdf(
    data: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_page_points: float = DEFAULT_MAX_PAGE_POINTS,
    max_render_pixels: int | None = None,
) -> Checked:
    """``Refused`` unless ``data`` is a readable PDF within the size, page-count and page-size
    caps."""
    checked, _ = _check_pdf_with_pixels(
        data,
        max_bytes=max_bytes,
        max_pages=max_pages,
        max_page_points=max_page_points,
        max_render_pixels=max_render_pixels,
    )
    return checked


def check_pdf_and_kind(
    data: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_page_points: float = DEFAULT_MAX_PAGE_POINTS,
    max_render_pixels: int | None = None,
    min_chars: int = MIN_BORN_DIGITAL_CHARS,
) -> tuple[Checked, PdfKind]:
    """Checks ``data`` once and classifies it as ``born_digital`` or ``scan``, capping scans
    at ``SCAN_MAX_RENDER_PIXELS`` when ``max_render_pixels`` is ``None``."""
    checked, total_pixels = _check_pdf_with_pixels(
        data,
        max_bytes=max_bytes,
        max_pages=max_pages,
        max_page_points=max_page_points,
        max_render_pixels=max_render_pixels,
    )
    document = _open(data)
    try:
        non_ws_chars = 0
        kind: PdfKind = "scan"
        for page in document:
            try:
                try:
                    textpage = page.get_textpage()
                    try:
                        page_text = str(textpage.get_text_bounded())
                    finally:
                        textpage.close()
                except Exception as e:
                    raise Refused(
                        "the file is not a PDF that can be read (damaged or protected)"
                    ) from e
            finally:
                page.close()
            non_ws_chars += sum(1 for ch in page_text if not ch.isspace())
            if non_ws_chars >= min_chars:
                kind = "born_digital"
                break
    finally:
        document.close()

    if kind == "scan" and max_render_pixels is None and total_pixels > SCAN_MAX_RENDER_PIXELS:
        raise Refused(
            f"the pages are too large together (more than {SCAN_MAX_RENDER_PIXELS:,} "
            f"pixels to read at {RENDER_DPI} dpi)"
        )
    return checked, kind


def detect_pdf_kind(
    data: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_pages: int = DEFAULT_MAX_PAGES,
    max_page_points: float = DEFAULT_MAX_PAGE_POINTS,
    max_render_pixels: int | None = None,
    min_chars: int = MIN_BORN_DIGITAL_CHARS,
) -> PdfKind:
    """Classifies a checked PDF as ``born_digital`` when its embedded text reaches ``min_chars``
    non-whitespace characters, else ``scan``."""
    _, kind = check_pdf_and_kind(
        data,
        max_bytes=max_bytes,
        max_pages=max_pages,
        max_page_points=max_page_points,
        max_render_pixels=max_render_pixels,
        min_chars=min_chars,
    )
    return kind


def _is_ole_encrypted_ooxml(data: bytes) -> bool:
    if not data.startswith(OLE2_SIGNATURE):
        return False
    probe = data[:65536]
    return any(
        marker in probe
        for marker in (
            b"EncryptedPackage",
            b"EncryptionInfo",
            b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00e\x00d\x00P\x00a\x00c\x00k\x00a\x00g\x00e",
            b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00i\x00o\x00n\x00I\x00n\x00f\x00o",
        )
    )


class _NonXmlEntryPrologFilter:
    """Detects whether a non-.xml/.rels ZIP entry begins with XML (across BOM/UTF-8/16/32 and
    arbitrary leading whitespace) in O(1) memory and checks its prolog if so."""

    def __init__(self, *, context: str) -> None:
        self._context = context
        self._head: bytearray | None = bytearray()
        self._bom = b""
        self._unit = 1
        self._ws_units: tuple[bytes, ...] = (b" ", b"\t", b"\r", b"\n")
        self._xml_prefixes: tuple[bytes, ...] = (b"<", b"\x4c\x5a", b"\x4c\x6f")
        self._decided: bool | None = None
        self._checker: XmlPrologChecker | None = None
        self._carry = bytearray()

    def _configure_from_head(self, head: bytes) -> bytes:
        if head.startswith(b"\xff\xfe\x00\x00"):
            self._bom, self._unit = head[:4], 4
            self._ws_units = (
                b" \x00\x00\x00",
                b"\t\x00\x00\x00",
                b"\r\x00\x00\x00",
                b"\n\x00\x00\x00",
            )
            self._xml_prefixes = (b"<\x00\x00\x00",)
            return head[4:]
        if head.startswith(b"\x00\x00\xfe\xff"):
            self._bom, self._unit = head[:4], 4
            self._ws_units = (
                b"\x00\x00\x00 ",
                b"\x00\x00\x00\t",
                b"\x00\x00\x00\r",
                b"\x00\x00\x00\n",
            )
            self._xml_prefixes = (b"\x00\x00\x00<",)
            return head[4:]
        if head.startswith(b"\xff\xfe"):
            self._bom, self._unit = head[:2], 2
            self._ws_units = (b" \x00", b"\t\x00", b"\r\x00", b"\n\x00")
            self._xml_prefixes = (b"<\x00",)
            return head[2:]
        if head.startswith(b"\xfe\xff"):
            self._bom, self._unit = head[:2], 2
            self._ws_units = (b"\x00 ", b"\x00\t", b"\x00\r", b"\x00\n")
            self._xml_prefixes = (b"\x00<",)
            return head[2:]
        if head.startswith(b"\xef\xbb\xbf"):
            self._bom = head[:3]
            return head[3:]
        elif (
            len(head) >= 4
            and head[0] in (0x20, 0x09, 0x0A, 0x0D, 0x3C)
            and head[1:4] == b"\x00\x00\x00"
        ):
            self._unit = 4
            self._ws_units = (
                b" \x00\x00\x00",
                b"\t\x00\x00\x00",
                b"\r\x00\x00\x00",
                b"\n\x00\x00\x00",
            )
            self._xml_prefixes = (b"<\x00\x00\x00",)
        elif (
            len(head) >= 4
            and head[0:3] == b"\x00\x00\x00"
            and head[3] in (0x20, 0x09, 0x0A, 0x0D, 0x3C)
        ):
            self._unit = 4
            self._ws_units = (
                b"\x00\x00\x00 ",
                b"\x00\x00\x00\t",
                b"\x00\x00\x00\r",
                b"\x00\x00\x00\n",
            )
            self._xml_prefixes = (b"\x00\x00\x00<",)
        elif len(head) >= 4 and head[0] != 0 and head[1] == 0 and head[2] != 0 and head[3] == 0:
            self._unit = 2
            self._ws_units = (b" \x00", b"\t\x00", b"\r\x00", b"\n\x00")
            self._xml_prefixes = (b"<\x00",)
        elif len(head) >= 4 and head[0] == 0 and head[1] != 0 and head[2] == 0 and head[3] != 0:
            self._unit = 2
            self._ws_units = (b"\x00 ", b"\x00\t", b"\x00\r", b"\x00\n")
            self._xml_prefixes = (b"\x00<",)
        return head

    def _scan_units(self, data: bytes, *, final: bool) -> None:
        self._carry.extend(data)
        pos = 0
        limit = len(self._carry)
        unit = self._unit
        while pos + unit <= limit:
            token = bytes(self._carry[pos : pos + unit])
            if token in self._ws_units:
                pos += unit
                continue
            if unit == 1 and token[0] == 0:
                pos += 1
                continue
            rem = bytes(self._carry[pos:])
            if len(rem) < max(len(p) for p in self._xml_prefixes) and not final:
                del self._carry[:pos]
                return
            if rem.startswith(self._xml_prefixes):
                self._decided = True
                self._checker = XmlPrologChecker(context=self._context)
                if self._bom:
                    self._checker.feed(self._bom)
                self._checker.feed(rem)
            else:
                self._decided = False
            self._carry.clear()
            return
        del self._carry[:pos]
        if final and self._carry:
            rem = bytes(self._carry)
            self._carry.clear()
            if rem.startswith(self._xml_prefixes):
                self._decided = True
                self._checker = XmlPrologChecker(context=self._context)
                if self._bom:
                    self._checker.feed(self._bom)
                self._checker.feed(rem)
            else:
                self._decided = False

    def feed(self, chunk: bytes) -> None:
        if not chunk or self._decided is False:
            return
        if self._checker is not None:
            if not self._checker.done:
                self._checker.feed(chunk)
            return
        if self._head is not None and len(self._head) < 4:
            self._head.extend(chunk)
            if len(self._head) < 4:
                return
            rem = self._configure_from_head(bytes(self._head))
            self._head = None
            self._scan_units(rem, final=False)
            return
        self._scan_units(chunk, final=False)

    def finish(self) -> None:
        if self._decided is False:
            return
        if self._checker is not None:
            self._checker.finish()
            return
        if self._head:
            rem = self._configure_from_head(bytes(self._head))
            self._head = None
            self._scan_units(rem, final=True)
        elif self._carry:
            self._scan_units(b"", final=True)
        if self._checker is not None:
            self._checker.finish()


def _raise_xml_refused(exc: ValueError) -> None:
    if "DTD" in str(exc):
        raise Refused("the spreadsheet contains disallowed XML DTD declarations") from exc
    raise Refused("the .xlsx workbook cannot be read (damaged XML)") from exc


def check_xlsx(
    data: bytes,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    max_uncompressed_bytes: int | None = None,
    max_zip_ratio: float = DEFAULT_MAX_ZIP_RATIO,
    max_zip_entries: int = DEFAULT_MAX_ZIP_ENTRIES,
    max_sheets: int = DEFAULT_MAX_SHEETS,
    max_rows: int = DEFAULT_MAX_ROWS,
    max_cols: int = DEFAULT_MAX_COLS,
) -> Checked:
    """``Refused`` unless ``data`` is a readable, unencrypted ``.xlsx`` workbook within the
    compressed/uncompressed byte, compression-ratio, sheet-count, and active row/column caps."""
    if not data:
        raise Refused("the file is empty")
    if len(data) > max_bytes:
        raise TooLarge(f"the file passes the size cap of {format_mb(max_bytes)} MB")
    eff_uncompressed = (
        xlsx_max_uncompressed_bytes(max_bytes)
        if max_uncompressed_bytes is None
        else max_uncompressed_bytes
    )
    if _is_ole_encrypted_ooxml(data):
        raise Refused("encrypted or password-protected spreadsheets are not accepted")
    if not data.startswith(ZIP_SIGNATURE):
        raise Refused("the file is not an .xlsx spreadsheet (it does not start with a ZIP header)")

    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            infolist = zf.infolist()
            if len(infolist) > max_zip_entries:
                raise Refused(
                    f"the spreadsheet archive has {len(infolist)} entries; the cap is"
                    f" {max_zip_entries}"
                )
            lower_names = {info.filename.lower() for info in infolist}
            if len(lower_names) != len(infolist):
                raise Refused("the spreadsheet archive contains duplicate member paths")
            basenames = {info.filename.rsplit("/", 1)[-1].lower() for info in infolist}
            if (
                any(info.flag_bits & 0x1 for info in infolist)
                or "encryptedpackage" in basenames
                or "encryptioninfo" in basenames
            ):
                raise Refused("encrypted or password-protected spreadsheets are not accepted")
            if "word/document.xml" in lower_names:
                raise Refused(DOCX_REFUSED_MESSAGE)
            if "xl/workbook.xml" not in lower_names:
                raise Refused("the file is not an .xlsx workbook (missing xl/workbook.xml)")
            already_decompressed = 0
            remaining_budget = eff_uncompressed
            for info in infolist:
                lower_name = info.filename.lower()
                if lower_name == "xl/styles.xml":
                    entry_cap = min(remaining_budget, _MAX_STYLES_XML_BYTES)
                elif lower_name in (
                    "[content_types].xml",
                    "xl/workbook.xml",
                ) or lower_name.endswith(".rels"):
                    entry_cap = min(remaining_budget, _MAX_METADATA_XML_BYTES)
                else:
                    entry_cap = remaining_budget

                is_xml_ext = lower_name.endswith((".xml", ".rels"))
                xml_checker = XmlPrologChecker(context="the spreadsheet") if is_xml_ext else None
                non_xml_filter = (
                    None if is_xml_ext else _NonXmlEntryPrologFilter(context="the spreadsheet")
                )
                entry_size = 0
                try:
                    for chunk in stream_bounded_zip_entry(
                        zf,
                        info,
                        remaining_budget,
                        max_uncompressed_bytes=eff_uncompressed,
                        compressed_archive_bytes=len(data),
                        already_decompressed_bytes=already_decompressed,
                        max_zip_ratio=max_zip_ratio,
                    ):
                        entry_size += len(chunk)
                        if entry_size > entry_cap:
                            raise Refused(
                                f"the spreadsheet metadata entry '{info.filename}' "
                                "exceeds the safety cap"
                            )
                        if xml_checker is not None:
                            if not xml_checker.done:
                                try:
                                    xml_checker.feed(chunk)
                                except ValueError as e:
                                    _raise_xml_refused(e)
                        elif non_xml_filter is not None:
                            try:
                                non_xml_filter.feed(chunk)
                            except ValueError as e:
                                _raise_xml_refused(e)
                    if xml_checker is not None and not xml_checker.done:
                        try:
                            xml_checker.finish()
                        except ValueError as e:
                            _raise_xml_refused(e)
                    elif non_xml_filter is not None:
                        try:
                            non_xml_filter.finish()
                        except ValueError as e:
                            _raise_xml_refused(e)
                except ValueError as e:
                    raise Refused(str(e)) from e
                already_decompressed += entry_size
                remaining_budget -= entry_size
    except Refused:
        raise
    except (zipfile.BadZipFile, OSError, EOFError) as e:
        raise Refused("the file is not a readable .xlsx ZIP archive") from e

    try:
        check_active_bounds(
            data,
            max_rows=max_rows,
            max_cols=max_cols,
            max_uncompressed_bytes=eff_uncompressed,
            max_zip_ratio=max_zip_ratio,
        )
    except ValueError as e:
        raise Refused(str(e)) from e

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as e:
        raise Refused("the .xlsx workbook cannot be read (damaged XML)") from e
    try:
        sheets = wb.worksheets
        sheet_count = len(sheets)
        if sheet_count < 1:
            raise Refused("the workbook has no worksheets")
        if sheet_count > max_sheets:
            raise Refused(f"the workbook has {sheet_count} sheets; the cap is {max_sheets}")
        for ws in sheets:
            ws.reset_dimensions()
            try:
                next(ws.iter_rows(max_row=1, max_col=1, values_only=True), None)
            except Exception as e:
                raise Refused(f"worksheet '{ws.title}' cannot be read (damaged XML)") from e
    finally:
        wb.close()

    return Checked(sha256=sha256_of(data), size_bytes=len(data), pages=sheet_count)
