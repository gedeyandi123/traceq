"""Unit tests for Slice 1 ingest hardening (#509):
- Streaming 1-page-at-a-time scan rendering, [150, 300] DPI clamping, and is_ocr_available()
- Explicit .docx refusal across PDF, XLSX, and upload metadata checks
- Fail-fast check_xlsx (ZIP signature, encrypted OOXML, uncompressed XML & ratio caps,
  sheet/row/col caps) and malformed XFD1048576 dimension protection in read_xlsx
- Born-digital vs scan PDF auto-detection (detect_pdf_kind)
"""

from __future__ import annotations

import inspect
import io
import time
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import openpyxl
import pytest
import typst
from PIL import Image
from pypdf import PdfWriter

from traceq.documents import scan
from traceq.documents.xlsx import read_xlsx
from traceq.uploads import checks
from traceq.uploads.checks import (
    Refused,
    TooLarge,
    check_not_docx,
    check_pdf,
    check_xlsx,
    detect_pdf_kind,
    sha256_of,
)


def _blank_pdf(pages: int = 1, side: float = 595.0) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=side, height=side)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _born_digital_pdf() -> bytes:
    source = (
        "#set page(width: 400pt, height: 400pt)\n"
        "= User Requirement Specification\n"
        "URS-001: The chamber temperature shall be controlled within 2.0 to 8.0 C.\n"
    )
    return typst.compile(source.encode("utf-8"))


def _image_pdf(px_width: int, px_height: int, page_pt: float = 595.0) -> bytes:
    """Create a 1-page PDF holding a single embedded raster image of ``px_width x px_height``."""
    img = Image.new("RGB", (px_width, px_height), color=(255, 255, 255))
    pdf_buf = io.BytesIO()
    # Save via PIL PDF writer at custom DPI so page width in pt matches ``page_pt``
    dpi = px_width / page_pt * 72.0
    img.save(pdf_buf, format="PDF", resolution=dpi)
    return pdf_buf.getvalue()


def _xlsx_bytes(sheets: int = 1, rows: list[tuple[Any, ...]] | None = None) -> bytes:
    wb = openpyxl.Workbook()
    first = wb.active
    assert first is not None
    first.title = "Sheet1"
    for row in rows or [("Req", "Critical"), ("URS-001", "Ya")]:
        first.append(list(row))
    for idx in range(2, sheets + 1):
        ws = wb.create_sheet(title=f"Sheet{idx}")
        ws.append(["H1", idx])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _patch_xlsx_sheet_xml(base_xlsx: bytes, sheet_xml: str) -> bytes:
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base_xlsx), "r") as zin,
        zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zout,
    ):
        for info in zin.infolist():
            if info.filename == "xl/worksheets/sheet1.xml":
                zout.writestr(info.filename, sheet_xml.encode("utf-8"))
            else:
                zout.writestr(info, zin.read(info.filename))
    return out.getvalue()


def _docx_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document><w:body/></w:document>")
    return buf.getvalue()


# --- 1. Scan OCR availability, streaming 1-page-at-a-time & DPI clamping ----------------


def test_scan_version_is_preserved_for_cached_ingest_entries() -> None:
    assert scan.SCAN_VERSION == "PP-OCRv6-small-rapidocr-3.10.0-2"


@pytest.mark.parametrize(
    ("has_rapidocr", "has_onnx", "expected"),
    [
        (True, True, True),
        (True, False, False),
        (False, True, False),
        (False, False, False),
    ],
)
def test_is_ocr_available_checks_both_optional_packages(
    monkeypatch: pytest.MonkeyPatch,
    has_rapidocr: bool,
    has_onnx: bool,
    expected: bool,
) -> None:
    def fake_find_spec(name: str) -> object | None:
        if name == "rapidocr":
            return object() if has_rapidocr else None
        if name == "onnxruntime":
            return object() if has_onnx else None
        return None

    monkeypatch.setattr(scan.importlib.util, "find_spec", fake_find_spec)
    assert scan.is_ocr_available() is expected


def test_scan_images_streams_one_page_at_a_time_and_closes_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rendered_pages: list[int] = []
    closed_docs: list[bool] = []

    class FakePage:
        def __init__(self, idx: int) -> None:
            self.idx = idx

        def get_width(self) -> float:
            return 595.0

        def get_objects(self, filter: Any = None) -> list[Any]:
            return []

        def render(self, scale: float) -> Any:
            rendered_pages.append(self.idx)
            img = Image.new("RGB", (int(595 * scale), int(595 * scale)))
            return SimpleNamespace(to_pil=lambda: img, close=lambda: None)

        def close(self) -> None:
            pass

    class FakePdfDocument:
        def __init__(self, _path: str) -> None:
            self._pages = [FakePage(1), FakePage(2), FakePage(3)]

        def __iter__(self) -> Any:
            return iter(self._pages)

        def close(self) -> None:
            closed_docs.append(True)

    def fake_module(name: str) -> Any:
        if name == "pypdfium2":
            return SimpleNamespace(PdfDocument=FakePdfDocument)
        if name == "pypdfium2.raw":
            return SimpleNamespace(FPDF_PAGEOBJ_IMAGE=1)
        raise AssertionError(f"unexpected module {name}")

    monkeypatch.setattr(scan, "_module", fake_module)
    dummy = tmp_path / "scan.pdf"
    dummy.write_bytes(_blank_pdf(3))

    gen = scan._images(dummy)
    assert inspect.isgenerator(gen)
    assert rendered_pages == []

    first_img, first_dpi = next(gen)
    assert rendered_pages == [1]
    assert first_dpi == 150.0
    assert first_img.mode == "RGB"

    # Closing early (e.g. exception mid-stream) still closes PdfDocument cleanly
    gen.close()
    assert closed_docs == [True]


def test_scan_images_clamps_dpi_between_150_and_300(tmp_path: Path) -> None:
    tiny_logo = tmp_path / "tiny_5dpi.pdf"
    tiny_logo.write_bytes(_image_pdf(40, 40, page_pt=595.0))  # ~4.8 DPI -> clamp to 150.0

    normal_scan = tmp_path / "normal_200dpi.pdf"
    normal_scan.write_bytes(_image_pdf(1653, 1653, page_pt=595.0))  # ~200 DPI -> keep ~200.0

    extreme_scan = tmp_path / "huge_1200dpi.pdf"
    extreme_scan.write_bytes(_image_pdf(9917, 100, page_pt=595.0))  # ~1200 DPI -> clamp to 300.0

    ((_, dpi_low),) = list(scan._images(tiny_logo))
    ((_, dpi_mid),) = list(scan._images(normal_scan))
    ((_, dpi_high),) = list(scan._images(extreme_scan))

    assert dpi_low == 150.0
    assert 199.0 <= dpi_mid <= 201.0
    assert dpi_high == 300.0


# --- 2. Explicit .docx refusal ----------------------------------------------------------


def test_docx_is_explicitly_refused_with_pdf_export_guidance() -> None:
    docx = _docx_bytes()
    with pytest.raises(Refused, match=r"(?i)docx.*PDF"):
        check_pdf(docx)
    with pytest.raises(Refused, match=r"(?i)docx.*PDF"):
        check_xlsx(docx)
    with pytest.raises(Refused, match=r"(?i)docx.*PDF"):
        check_not_docx(b"%PDF-1.4", filename="URS-AC01.docx")
    with pytest.raises(Refused, match=r"(?i)docx.*PDF"):
        check_not_docx(
            b"anything",
            content_type=(
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            ),
        )


# --- 3. Fail-fast check_xlsx & read_xlsx dimension bomb protection ----------------------


def test_valid_xlsx_is_accepted_and_counts_sheets() -> None:
    data = _xlsx_bytes(sheets=2)
    checked = check_xlsx(data)
    assert checked.sha256 == sha256_of(data)
    assert checked.size_bytes == len(data)
    assert checked.pages == 2


@pytest.mark.parametrize("bad", [b"", b"not a zip", b"%PDF-1.7"])
def test_non_xlsx_bytes_are_refused(bad: bytes) -> None:
    with pytest.raises(Refused):
        check_xlsx(bad)


def test_oversize_xlsx_raises_too_large() -> None:
    data = _xlsx_bytes(sheets=1)
    with pytest.raises(TooLarge):
        check_xlsx(data, max_bytes=100)


def test_encrypted_ooxml_is_refused() -> None:
    # 1. OLE2 Compound File header with EncryptedPackage stream name
    ole_encrypted = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64 + b"EncryptedPackage"
    with pytest.raises(Refused, match=r"(?i)encrypt|password"):
        check_xlsx(ole_encrypted)

    # 2. ZIP containing EncryptedPackage / EncryptionInfo entries
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("EncryptionInfo", b"info")
        zf.writestr("EncryptedPackage", b"cipher")
    with pytest.raises(Refused, match=r"(?i)encrypt|password"):
        check_xlsx(buf.getvalue())


def test_zip_without_workbook_xml_is_refused() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("hello.txt", b"world")
    with pytest.raises(Refused, match=r"xl/workbook\.xml"):
        check_xlsx(buf.getvalue())


def test_zip_bomb_uncompressed_cap_and_ratio_guard_refuse_fast() -> None:
    # Uncompressed XML exceeds max_uncompressed_bytes
    base = _xlsx_bytes(sheets=1)
    bomb_buf = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base), "r") as zin,
        zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout,
    ):
        for info in zin.infolist():
            zout.writestr(info, zin.read(info.filename))
        # Highly compressible zeros: ~2 MB uncompressed, ~2 KB compressed (>100x ratio)
        zout.writestr("xl/sharedStrings_extra.xml", b"0" * (2 * 1024 * 1024))
    bomb = bomb_buf.getvalue()

    with pytest.raises(Refused, match=r"(?i)uncompressed|cap"):
        check_xlsx(bomb, max_uncompressed_bytes=1 * 1024 * 1024)

    with pytest.raises(Refused, match=r"(?i)ratio|compress"):
        check_xlsx(bomb, max_uncompressed_bytes=50 * 1024 * 1024)


def test_spoofed_zipinfo_file_size_is_refused_without_full_decompression(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import struct

    payload_size = 2 * 1024 * 1024
    base = _xlsx_bytes(sheets=1)
    bomb_buf = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base), "r") as zin,
        zipfile.ZipFile(bomb_buf, "w", compression=zipfile.ZIP_DEFLATED) as zout,
    ):
        for info in zin.infolist():
            zout.writestr(info, zin.read(info.filename))
        zout.writestr("xl/sharedStrings_extra.xml", b"0" * payload_size)

    # Spoof Central Directory (PK\x01\x02) uncompressed file_size (offset +24, 4 bytes) to 10.
    raw = bytearray(bomb_buf.getvalue())
    packed_real = struct.pack("<I", payload_size)
    packed_spoof = struct.pack("<I", 10)
    cd_offset = raw.find(b"PK\x01\x02")
    assert cd_offset != -1
    idx = raw.find(packed_real, cd_offset)
    assert idx != -1
    raw[idx : idx + 4] = packed_spoof
    spoofed = bytes(raw)

    with zipfile.ZipFile(io.BytesIO(spoofed), "r") as zf:
        extra_info = zf.getinfo("xl/sharedStrings_extra.xml")
        assert extra_info.file_size == 10

    total_decompressed_in_stream = 0
    orig_open = zipfile.ZipFile.open

    def tracking_open(self: zipfile.ZipFile, name: Any, mode: Any = "r", pwd: Any = None) -> Any:
        fh = orig_open(self, name, mode, pwd)
        orig_read = fh.read

        def counting_read(n: int = -1) -> bytes:
            nonlocal total_decompressed_in_stream
            chunk = orig_read(n)
            total_decompressed_in_stream += len(chunk)
            return chunk

        fh.read = counting_read  # type: ignore[method-assign]
        return fh

    monkeypatch.setattr(zipfile.ZipFile, "open", tracking_open)
    with pytest.raises(Refused):
        check_xlsx(spoofed, max_uncompressed_bytes=256 * 1024)

    assert total_decompressed_in_stream < payload_size // 2


def test_xlsx_dtd_after_large_comment_is_refused() -> None:
    base = _xlsx_bytes(sheets=1)
    padded_dtd_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<!-- {'x' * 8192} -->\n"
        '<!DOCTYPE worksheet [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>\n'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData/>"
        "</worksheet>"
    )
    crafted = _patch_xlsx_sheet_xml(base, padded_dtd_xml)
    with pytest.raises(Refused, match=r"DTD"):
        check_xlsx(crafted)


def test_xlsx_sheet_row_and_column_caps_are_enforced() -> None:
    many_sheets = _xlsx_bytes(sheets=4)
    with pytest.raises(Refused, match=r"4 sheets.*cap is 3"):
        check_xlsx(many_sheets, max_sheets=3)

    base = _xlsx_bytes(sheets=1)
    far_row_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="5001"><c r="A5001" t="inlineStr"><is><t>too far</t></is></c></row>'
        "</sheetData></worksheet>"
    )
    with pytest.raises(Refused, match=r"row 5001.*cap is 5000"):
        check_xlsx(_patch_xlsx_sheet_xml(base, far_row_xml), max_rows=5000)

    far_col_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="1"><c r="CW1" t="inlineStr"><is><t>col 101</t></is></c></row>'
        "</sheetData></worksheet>"
    )
    with pytest.raises(Refused, match=r"column 101.*cap is 100"):
        check_xlsx(_patch_xlsx_sheet_xml(base, far_col_xml), max_cols=100)


def test_malformed_xfd1048576_dimension_does_not_iterate_million_empty_cells(
    tmp_path: Path,
) -> None:
    base = _xlsx_bytes(sheets=1)
    malformed_dim_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<dimension ref="A1:XFD1048576"/>'
        "<sheetData>"
        '<row r="1"><c r="A1" t="inlineStr"><is><t>ID</t></is></c>'
        '<c r="B1" t="inlineStr"><is><t>Critical</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><t>URS-001</t></is></c>'
        '<c r="B2" t="inlineStr"><is><t>Ya</t></is></c></row>'
        '<row r="1048576"><c r="XFD1048576" s="0"/></row>'
        "</sheetData></worksheet>"
    )
    crafted = _patch_xlsx_sheet_xml(base, malformed_dim_xml)
    xlsx_path = tmp_path / "malformed_dim.xlsx"
    xlsx_path.write_bytes(crafted)

    t0 = time.perf_counter()
    checked = check_xlsx(crafted)
    pages = read_xlsx(xlsx_path)
    elapsed = time.perf_counter() - t0

    assert elapsed < 1.0
    assert checked.pages == 1
    assert len(pages) == 1
    assert pages[0].text == "ID Critical\nURS-001 Ya"
    assert pages[0].tables[0].rows == (("ID", "Critical"), ("URS-001", "Ya"))

    # Direct read_xlsx on a sheet with an actual non-empty cell at XFD1048576 fails fast
    populated_far_xml = malformed_dim_xml.replace(
        '<c r="XFD1048576" s="0"/>',
        '<c r="XFD1048576" t="inlineStr"><is><t>x</t></is></c>',
    )
    far_path = tmp_path / "far_cell.xlsx"
    far_path.write_bytes(_patch_xlsx_sheet_xml(base, populated_far_xml))
    t1 = time.perf_counter()
    with pytest.raises(ValueError, match=r"row 1048576|column 16384"):
        read_xlsx(far_path)
    assert (time.perf_counter() - t1) < 1.0


# --- 4. detect_pdf_kind -----------------------------------------------------------------


def test_detect_pdf_kind_distinguishes_born_digital_and_scan() -> None:
    assert detect_pdf_kind(_born_digital_pdf()) == "born_digital"
    assert detect_pdf_kind(_blank_pdf(2)) == "scan"
    assert detect_pdf_kind(_image_pdf(400, 400)) == "scan"

    with pytest.raises(checks.TooLarge):
        detect_pdf_kind(_born_digital_pdf(), max_bytes=50)


def test_detect_pdf_kind_allows_large_born_digital_over_100_pages_but_rejects_scan_bomb() -> None:
    from pypdf import PdfWriter

    # 120 A4-ish blank pages (>400M px total) -> classified as scan -> refused at 400M scan cap
    scan_writer = PdfWriter()
    for _ in range(120):
        scan_writer.add_blank_page(width=595, height=842)
    scan_buf = io.BytesIO()
    scan_writer.write(scan_buf)
    with pytest.raises(Refused, match="400,000,000"):
        detect_pdf_kind(scan_buf.getvalue(), max_pages=120)

    # Same 120-page pixel budget with embedded text (>32 non-ws chars) -> born_digital -> accepted!
    source = (
        "#set page(width: 595pt, height: 842pt)\n"
        "#for i in range(119) [\n"
        "  URS-001: Chamber temperature shall remain between 2.0 and 8.0 C. #pagebreak()\n"
        "]\n"
        "URS-001: Final page verification text.\n"
    )
    born_120 = typst.compile(source.encode("utf-8"))
    assert detect_pdf_kind(born_120, max_pages=120) == "born_digital"


def test_xlsx_max_uncompressed_bytes_syncs_across_check_and_read_xlsx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from traceq.documents import xlsx as xlsx_mod
    from traceq.documents.xlsx import xlsx_max_uncompressed_bytes

    assert xlsx_max_uncompressed_bytes(10 * 1024 * 1024) == 50 * 1024 * 1024
    assert xlsx_max_uncompressed_bytes(25 * 1024 * 1024) == 125 * 1024 * 1024
    assert xlsx_max_uncompressed_bytes(50 * 1024 * 1024) == 250 * 1024 * 1024

    data = _xlsx_bytes(sheets=1)
    seen_caps: list[int] = []
    orig_bounds = xlsx_mod.check_active_bounds

    def spy_bounds(*args: Any, **kwargs: Any) -> None:
        seen_caps.append(int(kwargs["max_uncompressed_bytes"]))
        orig_bounds(*args, **kwargs)

    monkeypatch.setattr(checks, "check_active_bounds", spy_bounds)
    monkeypatch.setattr(xlsx_mod, "check_active_bounds", spy_bounds)

    # Default max_bytes=25 MB -> check_xlsx scales uncompressed cap to 125 MB
    check_xlsx(data, max_bytes=25 * 1024 * 1024)
    path = tmp_path / "sample.xlsx"
    path.write_bytes(data)
    read_xlsx(path, max_uncompressed_bytes=xlsx_max_uncompressed_bytes(25 * 1024 * 1024))
    assert seen_caps == [125 * 1024 * 1024, 125 * 1024 * 1024]


# --- 5. Post-PR #517 Hardening (UTF-16 DTD, rels worksheet paths, ZIP entry cap) ---------


def test_xlsx_utf16_dtd_is_refused() -> None:
    base = _xlsx_bytes(sheets=1)
    for encoding in ("utf-16-le", "utf-16-be"):
        bom = b"\xff\xfe" if encoding == "utf-16-le" else b"\xfe\xff"
        xml_text = (
            '<?xml version="1.0" encoding="UTF-16"?>'
            '<!DOCTYPE worksheet [<!ENTITY xxe "boom">]>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<sheetData/></worksheet>"
        )
        crafted = _patch_xlsx_sheet_xml(
            base,
            (bom + xml_text.encode(encoding)).decode("latin1"),  # placeholder replaced below
        )
        # Write raw UTF-16 bytes directly into ZIP entry
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(base), "r") as zin, zipfile.ZipFile(buf, "w") as zout:
            for item in zin.infolist():
                if item.filename == "xl/worksheets/sheet1.xml":
                    zout.writestr(item, bom + xml_text.encode(encoding))
                else:
                    zout.writestr(item, zin.read(item.filename))
        crafted = buf.getvalue()
        with pytest.raises(Refused, match=r"DTD"):
            check_xlsx(crafted)


def test_xlsx_relocated_worksheet_via_rels_enforces_active_bounds() -> None:
    base = _xlsx_bytes(sheets=1)
    far_row_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="5001"><c r="A5001" t="inlineStr"><is><t>far</t></is></c></row>'
        "</sheetData></worksheet>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base), "r") as zin, zipfile.ZipFile(buf, "w") as zout:
        for item in zin.infolist():
            if item.filename == "xl/worksheets/sheet1.xml":
                zout.writestr("xl/sheets/custom1.xml", far_row_xml.encode("utf-8"))
            elif item.filename == "xl/_rels/workbook.xml.rels":
                rels = (
                    zin.read(item.filename)
                    .decode("utf-8")
                    .replace("worksheets/sheet1.xml", "sheets/custom1.xml")
                )
                zout.writestr(item, rels.encode("utf-8"))
            else:
                zout.writestr(item, zin.read(item.filename))
    with pytest.raises(Refused, match=r"row 5001.*cap is 5000"):
        check_xlsx(buf.getvalue(), max_rows=5000)


def test_xlsx_and_docx_check_reject_excessive_zip_entries() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"/>',
        )
        for i in range(50):
            zf.writestr(f"empty_{i}.txt", b"")
    data = buf.getvalue()
    with pytest.raises(Refused, match=r"entries"):
        check_xlsx(data, max_zip_entries=10)
    with pytest.raises(Refused, match=r"entries"):
        checks.check_not_docx(data, max_zip_entries=10)


# --- 6. Epic #544 Audit Hardening (DoS, discovery bypasses, prolog DTDs, styles cap) ---


def test_xlsx_oversized_cell_col_and_row_refs_fail_fast(tmp_path: Path) -> None:
    base = _xlsx_bytes(sheets=1)
    huge_col = "A" * 200_000

    # 1. Empty cell with huge column letters (previously bypassed max_cols and hit O(N^2) CPU)
    empty_huge_col_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData><row r="1"><c r="{huge_col}1"/></row></sheetData></worksheet>'
    )
    t0 = time.perf_counter()
    with pytest.raises(Refused) as exc_info:
        check_xlsx(_patch_xlsx_sheet_xml(base, empty_huge_col_xml))
    assert (time.perf_counter() - t0) < 1.0
    assert "int_max_str_digits" not in str(exc_info.value)

    # 2. Non-empty cell with >7 col letters (must NOT fall back to current_col += 1)
    nonempty_over7_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="2"><c r="AAAAAAAA2" t="inlineStr"><is><t>x</t></is></c></row>'
        "</sheetData></worksheet>"
    )
    with pytest.raises(Refused):
        check_xlsx(_patch_xlsx_sheet_xml(base, nonempty_over7_xml))

    # 3. >12-digit row ref on <row r> and 5000-digit row ref on <c r> (no stdlib error leak)
    huge_row_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="9999999999999"/></sheetData></worksheet>'
    )
    with pytest.raises(Refused) as exc_row:
        check_xlsx(_patch_xlsx_sheet_xml(base, huge_row_xml))
    assert "int_max_str_digits" not in str(exc_row.value)

    huge_digit_cell_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData><row r="1"><c r="A{"9" * 5000}"/></row></sheetData></worksheet>'
    )
    t1 = time.perf_counter()
    with pytest.raises(Refused) as exc_cell:
        check_xlsx(_patch_xlsx_sheet_xml(base, huge_digit_cell_xml))
    assert (time.perf_counter() - t1) < 1.0
    assert "int_max_str_digits" not in str(exc_cell.value)

    far_path = tmp_path / "huge_col.xlsx"
    far_path.write_bytes(_patch_xlsx_sheet_xml(base, empty_huge_col_xml))
    t2 = time.perf_counter()
    with pytest.raises(ValueError):
        read_xlsx(far_path)
    assert (time.perf_counter() - t2) < 1.0


def test_xlsx_worksheet_rels_normalization_external_and_case_collision(tmp_path: Path) -> None:
    base = _xlsx_bytes(sheets=1)
    far_row_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<sheetData><row r="5001"><c r="A5001" t="inlineStr"><is><t>far</t></is></c></row>'
        "</sheetData></worksheet>"
    )

    # 1. Relative ./ and .. targets in workbook.xml.rels
    for rel_target, zip_member in (
        ("worksheets/../custom/sheet1.xml", "xl/custom/sheet1.xml"),
        ("./custom/sheet1.xml", "xl/custom/sheet1.xml"),
        ("../custom/sheet1.xml", "custom/sheet1.xml"),
    ):
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(base), "r") as zin, zipfile.ZipFile(buf, "w") as zout:
            for item in zin.infolist():
                if item.filename == "xl/worksheets/sheet1.xml":
                    zout.writestr(zip_member, far_row_xml.encode("utf-8"))
                elif item.filename == "xl/_rels/workbook.xml.rels":
                    rels = (
                        zin.read(item.filename)
                        .decode("utf-8")
                        .replace("/xl/worksheets/sheet1.xml", rel_target)
                    )
                    zout.writestr(item, rels.encode("utf-8"))
                else:
                    zout.writestr(item, zin.read(item.filename))
        payload = buf.getvalue()
        with pytest.raises(Refused, match=r"row 5001.*cap is 5000"):
            check_xlsx(payload, max_rows=5000)
        p = tmp_path / f"rel_{abs(hash(rel_target))}.xlsx"
        p.write_bytes(payload)
        with pytest.raises(ValueError, match=r"row 5001"):
            read_xlsx(p, max_rows=5000)

    # 2. Non-default workbook part declared in [Content_Types].xml
    buf_ct = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base), "r") as zin, zipfile.ZipFile(buf_ct, "w") as zout:
        for item in zin.infolist():
            if item.filename == "[Content_Types].xml":
                ct = (
                    zin.read(item.filename)
                    .decode("utf-8")
                    .replace("/xl/workbook.xml", "/custom/wb.xml")
                )
                zout.writestr(item, ct.encode("utf-8"))
            elif item.filename == "xl/workbook.xml":
                wb_bytes = zin.read(item.filename)
                zout.writestr(item, wb_bytes)  # decoy
                zout.writestr("custom/wb.xml", wb_bytes)
            elif item.filename == "xl/_rels/workbook.xml.rels":
                rels = (
                    zin.read(item.filename)
                    .decode("utf-8")
                    .replace("/xl/worksheets/sheet1.xml", "sheets/s1.xml")
                )
                zout.writestr("custom/_rels/wb.xml.rels", rels.encode("utf-8"))
            elif item.filename == "xl/worksheets/sheet1.xml":
                zout.writestr("custom/sheets/s1.xml", far_row_xml.encode("utf-8"))
            else:
                zout.writestr(item, zin.read(item.filename))
    with pytest.raises(Refused, match=r"row 5001.*cap is 5000"):
        check_xlsx(buf_ct.getvalue(), max_rows=5000)

    # 3. TargetMode="External" on worksheet rels is refused
    buf_ext = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base), "r") as zin, zipfile.ZipFile(buf_ext, "w") as zout:
        for item in zin.infolist():
            if item.filename == "xl/_rels/workbook.xml.rels":
                rels = (
                    zin.read(item.filename)
                    .decode("utf-8")
                    .replace(
                        'Target="/xl/worksheets/sheet1.xml"',
                        'Target="/xl/worksheets/sheet1.xml" TargetMode="External"',
                    )
                )
                zout.writestr(item, rels.encode("utf-8"))
            else:
                zout.writestr(item, zin.read(item.filename))
    with pytest.raises(Refused, match=r"(?i)external"):
        check_xlsx(buf_ext.getvalue())

    # 4. Duplicate case-insensitive ZIP member paths are refused by check_xlsx & checked by bounds
    buf_dup = io.BytesIO()
    benign_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData/></worksheet>"
    )
    with zipfile.ZipFile(io.BytesIO(base), "r") as zin, zipfile.ZipFile(buf_dup, "w") as zout:
        for item in zin.infolist():
            if item.filename == "xl/worksheets/sheet1.xml":
                zout.writestr("xl/worksheets/sheet1.xml", far_row_xml.encode("utf-8"))
                zout.writestr("xl/worksheets/SHEET1.xml", benign_xml.encode("utf-8"))
            else:
                zout.writestr(item, zin.read(item.filename))
    with pytest.raises(Refused, match=r"(?i)duplicate"):
        check_xlsx(buf_dup.getvalue(), max_rows=5000)
    dup_path = tmp_path / "dup.xlsx"
    dup_path.write_bytes(buf_dup.getvalue())
    with pytest.raises(ValueError, match=r"row 5001"):
        read_xlsx(dup_path, max_rows=5000)


def test_xlsx_dtd_bypasses_utf16_padded_utf32_and_non_xml_entry() -> None:
    base = _xlsx_bytes(sheets=1)
    dtd_decl_xml = (
        '<?xml version="1.0"?>'
        '<!DOCTYPE worksheet [<!ENTITY xxe "boom">]>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData/></worksheet>"
    )
    dtd_no_decl_xml = (
        '<!DOCTYPE worksheet [<!ENTITY xxe "boom">]>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        "<sheetData/></worksheet>"
    )

    # 1. Un-BOM'd UTF-16-LE DTD preceded by 100 UTF-16 spaces (200 bytes > 64-byte head)
    padded_utf16 = (b" \x00" * 100) + dtd_no_decl_xml.encode("utf-16-le")
    # 2. Un-BOM'd UTF-32-LE and UTF-32-BE, plus BOM'd UTF-32-LE
    unbom_utf32_le = dtd_decl_xml.encode("utf-32-le")
    unbom_utf32_be = dtd_decl_xml.encode("utf-32-be")
    bom_utf32_le = b"\xff\xfe\x00\x00" + dtd_decl_xml.encode("utf-32-le")

    for payload in (padded_utf16, unbom_utf32_le, unbom_utf32_be, bom_utf32_le):
        buf = io.BytesIO()
        with zipfile.ZipFile(io.BytesIO(base), "r") as zin, zipfile.ZipFile(buf, "w") as zout:
            for item in zin.infolist():
                if item.filename == "xl/worksheets/sheet1.xml":
                    zout.writestr(item, payload)
                else:
                    zout.writestr(item, zin.read(item.filename))
        with pytest.raises(Refused, match=r"DTD"):
            check_xlsx(buf.getvalue())

    # 3. Non-.xml entry padded with >64 KiB spaces (spans multiple chunks) before <!DOCTYPE ...>
    buf_nonxml = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base), "r") as zin, zipfile.ZipFile(buf_nonxml, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr(
            "xl/sharedStrings.dat",
            (b" " * (80 * 1024)) + dtd_no_decl_xml.encode("utf-8"),
        )
    with pytest.raises(Refused, match=r"DTD"):
        check_xlsx(buf_nonxml.getvalue())


def test_xlsx_oversized_styles_xml_is_refused_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    base = _xlsx_bytes(sheets=1)
    monkeypatch.setattr(checks, "_MAX_STYLES_XML_BYTES", 64 * 1024)
    padded_styles = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + b" " * (96 * 1024)
        + b"</styleSheet>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(base), "r") as zin, zipfile.ZipFile(buf, "w") as zout:
        for item in zin.infolist():
            if item.filename == "xl/styles.xml":
                zout.writestr(item, padded_styles)
            else:
                zout.writestr(item, zin.read(item.filename))
    with pytest.raises(Refused, match=r"(?i)styles\.xml|safety cap"):
        check_xlsx(buf.getvalue())
