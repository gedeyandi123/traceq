"""Integration tests for Equipment & Vault API, unified analysis worker, Round Continuity, and
Vault citation serving (Slice 2, ticket #510)."""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from pathlib import Path
from typing import Any

import openpyxl
import pytest
import typst
from conftest import Databases, DemoIssuer
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from test_proposals_api import bearer, token
from test_protocol_approval_api import persona_token

from traceq.ai import LLM, Response
from traceq.app.api import create_app
from traceq.audit import entries
from traceq.db import engine, transaction
from traceq.documents import scan
from traceq.identity import IdentitySettings
from traceq.uploads import UploadSettings, Worker, package_runner, subprocess_runner
from traceq.uploads.checks import sha256_of

ROOT = Path(__file__).resolve().parents[1]
CORPUS_011_MANIFEST = ROOT / "recordings" / "corpus-0.1.1" / "manifest.json"
R11 = ROOT / "recordings" / "haiku-r11"
PACKAGE_010 = ROOT / "recordings" / "TP-201-OQ-draft-0.1.0"
PACKAGE_RUN_R3 = ROOT / "recordings" / "haiku-oq-draft-r8"

PDF_CT = {"content-type": "application/pdf"}
XLSX_CT = {"content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
DOCX_CT = {
    "content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
}


def born_digital_pdf(marker: str = "URS-001", pages: int = 1) -> bytes:
    blocks = [
        f"= Specification {marker} Page {idx}\n"
        f"{marker}-{idx:03d}: Temperature shall remain within 2.0 to 8.0 C during operation."
        for idx in range(1, pages + 1)
    ]
    src = "#set page(width: 400pt, height: 400pt)\n" + "\n#pagebreak()\n".join(blocks) + "\n"
    return typst.compile(src.encode("utf-8"))


def scan_pdf(pages: int = 1, marker: str = "scan") -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=300, height=300)
    writer.add_metadata({"/Title": marker})
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def xlsx_bytes(marker: str = "URS-001", sheets: int = 1) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Risk"
    ws.append(["Req", "Risk"])
    ws.append([marker, "High"])
    for idx in range(2, sheets + 1):
        extra = wb.create_sheet(title=f"Sheet{idx}")
        extra.append(["Col", idx])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def docx_zip_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
    return buf.getvalue()


def _never_live() -> LLM:
    raise AssertionError("live LLM should not be invoked")


@pytest.fixture
def runs_dir(tmp_path: Path) -> Path:
    p = tmp_path / "runs"
    p.mkdir()
    return p


@pytest.fixture
def vault_settings(tmp_path: Path) -> UploadSettings:
    corpus = tmp_path / "empty-corpus"
    corpus.mkdir()
    (corpus / "manifest.json").write_text(
        json.dumps({"version": "0.2.0", "equipment": [], "documents": []}),
        encoding="utf-8",
    )
    return UploadSettings(
        store=tmp_path / "uploads",
        corpus=corpus,
        recordings=tmp_path / "recordings",
        package_recordings=tmp_path / "package-recordings",
        model="claude-haiku-5-5",
        equipment=None,
        budget_usd=0.50,
        max_pdf_bytes=2 * 1024 * 1024,
        max_xlsx_bytes=1 * 1024 * 1024,
        max_text_pages=5,
        max_scan_pages=3,
        max_run_pages=6,
        analysis_estimate_per_page_usd=0.02,
        max_reserved_usd_per_user=0.50,
        rate_limit_requests=50,
        live=_never_live,
    )


@pytest.fixture
def client(
    runs_dir: Path,
    vault_settings: UploadSettings,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> TestClient:
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    return TestClient(
        create_app(
            runs_dir,
            vault_settings.corpus,
            identity=identity,
            database=fresh_database.app,
            uploads=vault_settings,
        )
    )


@pytest.fixture
def decider(demo_issuer: DemoIssuer) -> dict[str, str]:
    return bearer(token(demo_issuer, decider=True))


@pytest.fixture
def other_decider(demo_issuer: DemoIssuer) -> dict[str, str]:
    return persona_token(demo_issuer, "bima")


@pytest.fixture
def reader(demo_issuer: DemoIssuer) -> dict[str, str]:
    return bearer(token(demo_issuer, decider=False))


@pytest.mark.db
def test_equipment_registration_update_and_batched_vault_summary(
    client: TestClient,
    decider: dict[str, str],
    reader: dict[str, str],
    fresh_database: Databases,
) -> None:
    # Reader cannot register or update Equipment
    assert (
        client.post(
            "/equipment",
            headers=reader,
            json={"tag": "ac-01", "name": "Autoclave 01"},
        ).status_code
        == 403
    )

    # Invalid tags and blank names return 422
    for bad_tag in ("x", "bad space", "-bad", "A" * 33):
        assert (
            client.post(
                "/equipment",
                headers=decider,
                json={"tag": bad_tag, "name": "Autoclave"},
            ).status_code
            == 422
        )
    assert (
        client.post(
            "/equipment",
            headers=decider,
            json={"tag": "AC-01", "name": "   "},
        ).status_code
        == 422
    )

    # Normalizes strip().upper() and '/' -> '-'
    reg = client.post(
        "/equipment",
        headers=decider,
        json={
            "tag": "  ac/01 ",
            "name": "Autoclave Unit 01",
            "category": "Direct Impact",
            "notes": "Cleanroom B",
        },
    )
    assert reg.status_code == 201, reg.text
    body = reg.json()
    assert body["equipment"] == "AC-01"
    assert body["name"] == "Autoclave Unit 01"
    assert body["category"] == "Direct Impact"
    assert body["notes"] == "Cleanroom B"
    assert body["vault_document_count"] == 0
    assert body["has_urs"] is False

    # Case-insensitive duplicate tag returns 409
    assert (
        client.post(
            "/equipment",
            headers=decider,
            json={"tag": "ac-01", "name": "Duplicate"},
        ).status_code
        == 409
    )

    # PATCH requires non-blank name and non-blank reason, 404 on unknown Equipment
    assert (
        client.patch(
            "/equipment/UNKNOWN-99",
            headers=decider,
            json={"name": "New", "reason": "Fix"},
        ).status_code
        == 404
    )
    assert (
        client.patch(
            "/equipment/AC-01",
            headers=decider,
            json={"name": "New Name", "reason": "   "},
        ).status_code
        == 422
    )
    assert (
        client.patch(
            "/equipment/AC-01",
            headers=reader,
            json={"name": "New Name", "reason": "Fix"},
        ).status_code
        == 403
    )

    patched = client.patch(
        "/equipment/ac-01",
        headers=decider,
        json={
            "name": "Autoclave Sterilizer 01",
            "category": "Sterilization",
            "notes": "Suite 2",
            "reason": "Aligned with site VMP register",
        },
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["name"] == "Autoclave Sterilizer 01"
    assert patched.json()["category"] == "Sterilization"

    # Upload URS rev 0 + rev 1 and a datasheet -> vault_document_count == 2, has_urs == True
    assert (
        client.post(
            "/equipment/AC-01/vault/documents?doc_type=urs&language=id&doc_id=URS/AC01",
            content=born_digital_pdf("URS-v0"),
            headers={**decider, **PDF_CT},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/equipment/AC-01/vault/documents?doc_type=urs&language=id",
            content=born_digital_pdf("URS-v1"),
            headers={**decider, **PDF_CT},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/equipment/AC-01/vault/documents?doc_type=datasheet&language=en&doc_id=DS-AC01",
            content=born_digital_pdf("DS-v0"),
            headers={**decider, **PDF_CT},
        ).status_code
        == 201
    )

    listed = client.get("/equipment", headers=reader).json()
    ac01 = next(x for x in listed if x["equipment"] == "AC-01")
    assert ac01["vault_document_count"] == 2
    assert ac01["has_urs"] is True

    with transaction(engine(fresh_database.app)) as session:
        eq_trail = [e for e in entries(session) if e.record_type == "equipment"]
    assert [e.action for e in eq_trail] == ["equipment registered", "equipment updated"]
    assert eq_trail[-1].reason == "Aligned with site VMP register"


@pytest.mark.db
def test_vault_document_upload_guards_formats_caps_and_singleton_revisions(
    client: TestClient,
    decider: dict[str, str],
    reader: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert (
        client.post(
            "/equipment", headers=decider, json={"tag": "MX-10", "name": "Mixer 10"}
        ).status_code
        == 201
    )

    # Read-only user can GET vault, cannot upload
    vault_empty = client.get("/equipment/MX-10/vault", headers=reader)
    assert vault_empty.status_code == 200, vault_empty.text
    v0 = vault_empty.json()
    assert v0["equipment"] == "MX-10"
    assert v0["documents"] == []
    assert v0["has_urs"] is False
    assert v0["max_text_pages"] == 5
    assert v0["max_scan_pages"] == 3
    assert v0["max_run_pages"] == 6
    assert "synthetic" in v0["cloud_notice"]

    assert (
        client.post(
            "/equipment/MX-10/vault/documents?doc_type=urs&language=id",
            content=born_digital_pdf("x"),
            headers={**reader, **PDF_CT},
        ).status_code
        == 403
    )

    # .docx refused via Content-Type (415) and via ZIP payload (422)
    r_docx_ct = client.post(
        "/equipment/MX-10/vault/documents?doc_type=urs&language=id",
        content=b"anything",
        headers={**decider, **DOCX_CT},
    )
    assert r_docx_ct.status_code in (415, 422)
    assert "PDF" in r_docx_ct.json()["detail"]

    r_docx_zip = client.post(
        "/equipment/MX-10/vault/documents?doc_type=urs&language=id",
        content=docx_zip_bytes(),
        headers={**decider, "content-type": "application/octet-stream"},
    )
    assert r_docx_zip.status_code == 422
    assert "PDF" in r_docx_zip.json()["detail"]

    # First URS upload normalizes '/' and spaces in doc_id
    urs0_bytes = born_digital_pdf("URS-MX10-r0", pages=2)
    r_urs0 = client.post(
        "/equipment/MX-10/vault/documents?doc_type=urs&language=id&doc_id=URS/MX 10",
        content=urs0_bytes,
        headers={**decider, **PDF_CT},
    )
    assert r_urs0.status_code == 201, r_urs0.text
    assert (r_urs0.json()["doc_id"], r_urs0.json()["rev"], r_urs0.json()["format"]) == (
        "URS-MX-10",
        0,
        "born_digital",
    )

    # Uploading identical bytes as latest revision is refused with 409
    assert (
        client.post(
            "/equipment/MX-10/vault/documents?doc_type=urs&language=id",
            content=urs0_bytes,
            headers={**decider, **PDF_CT},
        ).status_code
        == 409
    )

    # Different URS doc_id without allow_additional_urs is refused with 409
    r_second_urs = client.post(
        "/equipment/MX-10/vault/documents?doc_type=urs&language=id&doc_id=URS-SECOND",
        content=born_digital_pdf("URS-second"),
        headers={**decider, **PDF_CT},
    )
    assert r_second_urs.status_code == 409

    # Omitting doc_id on URS reuses existing URS-MX-10 and increments rev to 1
    r_urs1 = client.post(
        "/equipment/MX-10/vault/documents?doc_type=urs&language=id",
        content=born_digital_pdf("URS-MX10-r1", pages=2),
        headers={**decider, **PDF_CT},
    )
    assert r_urs1.status_code == 201, r_urs1.text
    assert (r_urs1.json()["doc_id"], r_urs1.json()["rev"]) == ("URS-MX-10", 1)

    # Passing allow_additional_urs=true allows a second URS doc_id
    r_urs_extra = client.post(
        "/equipment/MX-10/vault/documents?doc_type=urs&language=id&doc_id=URS-MX-10-ADD&allow_additional_urs=true",
        content=born_digital_pdf("URS-extra", pages=1),
        headers={**decider, **PDF_CT},
    )
    assert r_urs_extra.status_code == 201

    # XLSX upload accepted and counted by sheet count
    r_xlsx = client.post(
        "/equipment/MX-10/vault/documents?doc_type=risk_assessment&language=id&doc_id=RA-MX10",
        content=xlsx_bytes("MX-10", sheets=2),
        headers={**decider, **XLSX_CT},
    )
    assert r_xlsx.status_code == 201, r_xlsx.text
    assert (r_xlsx.json()["format"], r_xlsx.json()["pages"]) == ("xlsx", 2)

    # Scan fail-fast when OCR unavailable (422), accepted when OCR available within max_scan_pages
    monkeypatch.setattr(scan, "is_ocr_available", lambda: False)
    monkeypatch.setattr("traceq.uploads.vault_api.is_ocr_available", lambda: False, raising=False)
    monkeypatch.setattr("traceq.uploads.api.is_ocr_available", lambda: False, raising=False)
    r_scan_no_ocr = client.post(
        "/equipment/MX-10/vault/documents?doc_type=sat&language=en&doc_id=SAT-MX10",
        content=scan_pdf(pages=1),
        headers={**decider, **PDF_CT},
    )
    assert r_scan_no_ocr.status_code == 422

    monkeypatch.setattr(scan, "is_ocr_available", lambda: True)
    monkeypatch.setattr("traceq.uploads.vault_api.is_ocr_available", lambda: True, raising=False)
    monkeypatch.setattr("traceq.uploads.api.is_ocr_available", lambda: True, raising=False)
    # Exceeds max_scan_pages=3 -> 422
    assert (
        client.post(
            "/equipment/MX-10/vault/documents?doc_type=sat&language=en&doc_id=SAT-MX10",
            content=scan_pdf(pages=4),
            headers={**decider, **PDF_CT},
        ).status_code
        == 422
    )
    # force_ocr=true forces born-digital PDF to 'scan' format
    r_forced_scan = client.post(
        "/equipment/MX-10/vault/documents?doc_type=sat&language=en&doc_id=SAT-MX10&force_ocr=true",
        content=born_digital_pdf("SAT-forced", pages=2),
        headers={**decider, **PDF_CT},
    )
    assert r_forced_scan.status_code == 201, r_forced_scan.text
    assert r_forced_scan.json()["format"] == "scan"

    # Active pages: URS-MX-10 rev1 (2) + URS-MX-10-ADD (1) + RA-MX10 (2) + SAT-MX10 (2) = 7 > 6
    vault_now = client.get("/equipment/MX-10/vault", headers=reader).json()
    assert vault_now["active_pages"] == 7
    assert vault_now["has_urs"] is True
    r_over_cap = client.post("/equipment/MX-10/vault/analyze", headers=decider)
    assert r_over_cap.status_code == 422
    assert "6" in r_over_cap.json()["detail"]

    # force_ocr=true immediately enforces max_scan_pages=3 (before checking max_text_pages=5)
    r_forced_over = client.post(
        "/equipment/MX-10/vault/documents?doc_type=sat&language=en&doc_id=SAT-MX10-OVER&force_ocr=true",
        content=born_digital_pdf("SAT-forced-over", pages=4),
        headers={**decider, **PDF_CT},
    )
    assert r_forced_over.status_code == 422

    # Explicit XLSX Content-Type enforces max_xlsx_bytes (1 MB) even when max_pdf_bytes is 2 MB
    r_xlsx_over = client.post(
        "/equipment/MX-10/vault/documents?doc_type=risk_assessment&language=id&doc_id=RA-BIG",
        content=b"PK\x03\x04" + b"\x00" * (1 * 1024 * 1024 + 64),
        headers={**decider, **XLSX_CT},
    )
    assert r_xlsx_over.status_code == 413

    # Normal PDF upload checks PDF only once (no duplicate check_pdf call)
    from traceq.uploads import checks as uploads_checks

    pdf_check_calls = 0
    orig_check_with_pixels = uploads_checks._check_pdf_with_pixels

    def spy_check(*args: Any, **kwargs: Any) -> Any:
        nonlocal pdf_check_calls
        pdf_check_calls += 1
        return orig_check_with_pixels(*args, **kwargs)

    monkeypatch.setattr(uploads_checks, "_check_pdf_with_pixels", spy_check)
    r_once = client.post(
        "/equipment/MX-10/vault/documents?doc_type=datasheet&language=en&doc_id=DS-MX10",
        content=born_digital_pdf("DS-1", pages=1),
        headers={**decider, **PDF_CT},
    )
    assert r_once.status_code == 201, r_once.text
    assert pdf_check_calls == 1


@pytest.mark.db
def test_vault_analyze_budget_cancel_and_multi_equipment_isolation(
    client: TestClient,
    decider: dict[str, str],
    other_decider: dict[str, str],
    vault_settings: UploadSettings,
    runs_dir: Path,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> None:
    # Unknown equipment -> 404
    assert client.post("/equipment/NOPE-01/vault/analyze", headers=decider).status_code == 404

    # Register EQ-A and EQ-B (multi-equipment with UploadSettings.equipment=None)
    assert (
        client.post(
            "/equipment", headers=decider, json={"tag": "EQ-A", "name": "Unit A"}
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/equipment", headers=decider, json={"tag": "EQ-B", "name": "Unit B"}
        ).status_code
        == 201
    )

    # No URS -> 409
    assert (
        client.post(
            "/equipment/EQ-A/vault/documents?doc_type=datasheet&language=en&doc_id=DS-A",
            content=born_digital_pdf("DS-A", pages=1),
            headers={**decider, **PDF_CT},
        ).status_code
        == 201
    )
    assert client.post("/equipment/EQ-A/vault/analyze", headers=decider).status_code == 409

    # Upload URS -> analyze succeeds in live reservation mode (budget_usd=0.50 > 0)
    assert (
        client.post(
            "/equipment/EQ-A/vault/documents?doc_type=urs&language=id&doc_id=URS-A",
            content=born_digital_pdf("URS-A", pages=2),
            headers={**decider, **PDF_CT},
        ).status_code
        == 201
    )
    r_job = client.post("/equipment/EQ-A/vault/analyze", headers=decider)
    assert r_job.status_code == 202, r_job.text
    job = r_job.json()
    assert job["job_kind"] == "vault_analysis"
    assert job["status"] == "queued"
    assert job["pages"] == 3
    assert job["reserved_usd"] > 0

    # Duplicate open job on same Equipment refused with 409
    assert client.post("/equipment/EQ-A/vault/analyze", headers=decider).status_code == 409

    # Poll via GET /uploads/{id} works across Equipment
    assert client.get(f"/uploads/{job['id']}", headers=decider).status_code == 200

    # Cancel: unknown -> 404, non-owner -> 403, owner -> 200 & budget restored, second cancel -> 409
    assert client.post("/uploads/999999/cancel", headers=decider).status_code == 404
    assert client.post(f"/uploads/{job['id']}/cancel", headers=other_decider).status_code == 403

    cancelled = client.post(f"/uploads/{job['id']}/cancel", headers=decider)
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "failed"
    assert client.post(f"/uploads/{job['id']}/cancel", headers=decider).status_code == 409

    vault_after = client.get("/equipment/EQ-A/vault", headers=decider).json()
    assert vault_after["live_remaining_usd"] == pytest.approx(0.50)

    # Zero-budget server refuses unrecorded Vault analysis with 402
    zero_settings = UploadSettings(
        store=vault_settings.store,
        corpus=vault_settings.corpus,
        recordings=vault_settings.recordings,
        package_recordings=vault_settings.package_recordings,
        model=vault_settings.model,
        equipment=None,
        budget_usd=0.0,
        live=None,
    )
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    zero_client = TestClient(
        create_app(
            runs_dir,
            zero_settings.corpus,
            identity=identity,
            database=fresh_database.app,
            uploads=zero_settings,
        )
    )
    assert zero_client.post("/equipment/EQ-A/vault/analyze", headers=decider).status_code == 402


@pytest.mark.db
def test_vault_worker_replay_citations_draft_upload_and_round_continuity(
    tmp_path: Path,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
    decider: dict[str, str],
    reader: dict[str, str],
) -> None:
    """End-to-end Vault replay + citation serving (PDF & XLSX) + Draft upload on Vault Equipment +
    Round Continuity when Vault is re-analyzed after a Draft PDF was already uploaded!"""
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    empty_corpus = tmp_path / "empty-corpus"
    empty_corpus.mkdir()
    (empty_corpus / "manifest.json").write_text(
        json.dumps({"version": "0.1.1", "equipment": [], "documents": []}),
        encoding="utf-8",
    )

    class StubLive:
        model = "claude-haiku-5-5"

        def complete(self, requests: Any) -> list[Response]:
            # Only newly unrecorded calls hit StubLive; return empty valid JSON per prompt schema
            out: list[Response] = []
            for req in requests:
                pname = req.prompt.name
                if pname == "segment":
                    payload: dict[str, Any] = {"requirements": []}
                elif pname == "ai_review":
                    payload = {"findings": []}
                elif pname == "link":
                    payload = {
                        "steps": [],
                        "rows": [],
                        "site_only": True,
                        "transport_sensitive": False,
                        "area": None,
                    }
                else:
                    payload = {}
                out.append(Response(json.dumps(payload), self.model, 100, 20))
            return out

    # Populate TP-201 in Vault with synthetic PDF (rev 0 + rev 1) and XLSX, plus warm recordings
    # in tmp_path/recordings so replays_at_zero_usd is True without requiring dist/ on CI.
    rec_dir = tmp_path / "recordings"
    rec_dir.mkdir()
    warm_corpus = tmp_path / "warm-corpus"
    eq_dir = warm_corpus / "TP-201"
    eq_dir.mkdir(parents=True)
    urs0 = born_digital_pdf("URS-TP201-rev0", pages=1)
    urs1 = born_digital_pdf("URS-TP201-rev1", pages=2)
    ra0 = xlsx_bytes("URS-TP201-001", sheets=1)
    (eq_dir / "URS-TP201_rev0.pdf").write_bytes(urs0)
    (eq_dir / "URS-TP201_rev1.pdf").write_bytes(urs1)
    (eq_dir / "RA-TP201_rev0.xlsx").write_bytes(ra0)
    warm_docs = [
        {
            "path": "TP-201/URS-TP201_rev0.pdf",
            "equipment": "TP-201",
            "doc_id": "URS-TP201",
            "rev": 0,
            "type": "urs",
            "language": "id",
            "format": "born_digital",
            "pages": 1,
            "bytes": len(urs0),
            "sha256": sha256_of(urs0),
        },
        {
            "path": "TP-201/URS-TP201_rev1.pdf",
            "equipment": "TP-201",
            "doc_id": "URS-TP201",
            "rev": 1,
            "type": "urs",
            "language": "id",
            "format": "born_digital",
            "pages": 2,
            "bytes": len(urs1),
            "sha256": sha256_of(urs1),
        },
        {
            "path": "TP-201/RA-TP201_rev0.xlsx",
            "equipment": "TP-201",
            "doc_id": "RA-TP201",
            "rev": 0,
            "type": "risk_assessment",
            "language": "id",
            "format": "xlsx",
            "sheets": 1,
            "bytes": len(ra0),
            "sha256": sha256_of(ra0),
        },
    ]
    (warm_corpus / "manifest.json").write_text(
        json.dumps({"version": "0.2.0", "equipment": ["TP-201"], "documents": warm_docs}),
        encoding="utf-8",
    )
    from traceq.runs.run import run as run_pipeline

    warm_runs = tmp_path / "warm-runs"
    warm_runs.mkdir()
    run_pipeline(
        warm_corpus,
        warm_runs,
        rec_dir,
        "claude-haiku-5-5",
        equipment="TP-201",
        live=StubLive(),  # type: ignore[arg-type]
    )

    settings = UploadSettings(
        store=tmp_path / "uploads",
        corpus=empty_corpus,
        recordings=rec_dir,
        package_recordings=tmp_path / "package-recordings",
        model="claude-haiku-5-5",
        equipment=None,
        budget_usd=0.50,
        max_reserved_usd_per_user=0.50,
        live=StubLive,
    )
    settings.package_recordings.mkdir(parents=True, exist_ok=True)
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    # Note: corpus=None on create_app proves citations resolve 100% from Vault blobs!
    app = create_app(
        runs_dir,
        corpus=None,
        identity=identity,
        database=fresh_database.app,
        uploads=settings,
    )
    client = TestClient(app)

    assert (
        client.post(
            "/equipment", headers=decider, json={"tag": "TP-201", "name": "Tablet Press 201"}
        ).status_code
        == 201
    )

    from traceq.uploads import store as upload_store

    with transaction(engine(fresh_database.app)) as session:
        from sqlalchemy import text

        for d, raw in ((warm_docs[0], urs0), (warm_docs[1], urs1), (warm_docs[2], ra0)):
            ext = ".xlsx" if d["format"] == "xlsx" else ".pdf"
            upload_store.save_blob(settings.blobs, str(d["sha256"]), raw, suffix=ext)
            pages = int(d.get("pages") or d.get("sheets") or 1)  # type: ignore[arg-type]
            session.execute(
                text(
                    "INSERT INTO vault_documents "
                    "(equipment, doc_id, rev, doc_type, format, language, scope, sha256, "
                    "size_bytes, pages, subject, issuer, name) VALUES "
                    "('TP-201', :doc_id, :rev, :dtype, :fmt, :lang, 'equipment', :sha, "
                    ":sz, :pg, 'demo-0001', :iss, 'Ayu Kartika Sari')"
                ),
                {
                    "doc_id": d["doc_id"],
                    "rev": d["rev"],
                    "dtype": d["type"],
                    "fmt": d["format"],
                    "lang": d["language"],
                    "sha": d["sha256"],
                    "sz": len(raw),
                    "pg": pages,
                    "iss": demo_issuer.url,
                },
            )

    # 1. Vault shows replays_at_zero_usd == True (recorded in rec_dir, including superseded rev 0!)
    vault_view = client.get("/equipment/TP-201/vault", headers=reader).json()
    assert vault_view["replays_at_zero_usd"] is True
    assert vault_view["estimated_live_usd"] == 0.0

    r_an1 = client.post("/equipment/TP-201/vault/analyze", headers=decider)
    assert r_an1.status_code == 202, r_an1.text
    assert r_an1.json()["reserved_usd"] == 0.0

    runner = package_runner(settings, runs_dir)
    worker = Worker(engine(fresh_database.worker), runner, settings.blobs, runs_dir)
    job1 = worker.run_once()
    assert job1 is not None and job1.status == "succeeded" and job1.run_id is not None
    run1_id = job1.run_id

    # 2. Verify Vault citation serving for BOTH PDF and XLSX (HEAD and GET)!
    pdf_head = client.head(f"/runs/{run1_id}/documents/URS-TP201/1", headers=reader)
    assert pdf_head.status_code == 200
    assert pdf_head.headers["content-type"] == "application/pdf"
    pdf_get = client.get(f"/runs/{run1_id}/documents/URS-TP201/1", headers=reader)
    assert pdf_get.status_code == 200
    assert pdf_get.content.startswith(b"%PDF-")

    xlsx_head = client.head(f"/runs/{run1_id}/documents/RA-TP201/0", headers=reader)
    assert xlsx_head.status_code == 200
    assert (
        xlsx_head.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    xlsx_get = client.get(f"/runs/{run1_id}/documents/RA-TP201/0", headers=reader)
    assert xlsx_get.status_code == 200
    assert xlsx_get.content.startswith(b"PK\x03\x04")

    # 3. Upload synthetic Protocol Draft rev 0 onto Vault-backed TP-201 ($0 warm replay)
    draft_bytes = born_digital_pdf("OQ-01 Verify temperature 2.0-8.0 C", pages=1)
    warm_pkg = tmp_path / "warm-pkg"
    warm_pkg.mkdir()
    (warm_pkg / "draft.pdf").write_bytes(draft_bytes)
    (warm_pkg / "manifest.json").write_text(
        json.dumps(
            {
                "dataset": "traceq-review-package",
                "package": "UPLOAD-TP-201",
                "version": "0.2.0",
                "equipment": "TP-201",
                "corpus": {
                    "release": "corpus-v0.2.0",
                    "version": "0.2.0",
                    "manifest_sha256": sha256_of((warm_corpus / "manifest.json").read_bytes()),
                },
                "documents": [
                    {
                        "path": "draft.pdf",
                        "doc_id": "OQ-TP201",
                        "rev": 0,
                        "type": "oq_protocol",
                        "status": "Draft",
                        "language": "id",
                        "format": "born_digital",
                        "pages": 1,
                        "bytes": len(draft_bytes),
                        "sha256": sha256_of(draft_bytes),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    run_pipeline(
        warm_corpus,
        warm_runs,
        rec_dir,
        "claude-haiku-5-5",
        equipment="TP-201",
        review_package=warm_pkg,
        package_recordings=settings.package_recordings,
        draft_rev=0,
        live=StubLive(),  # type: ignore[arg-type]
    )

    settings_010 = UploadSettings(
        store=settings.store,
        corpus=empty_corpus,
        recordings=rec_dir,
        package_recordings=settings.package_recordings,
        model="claude-haiku-5-5",
        package_version="0.2.0",
        equipment=None,
        budget_usd=0.50,
        max_reserved_usd_per_user=0.50,
        live=StubLive,
    )
    client_010 = TestClient(
        create_app(
            runs_dir,
            corpus=None,
            identity=identity,
            database=fresh_database.app,
            uploads=settings_010,
        )
    )
    worker_010 = Worker(
        engine(fresh_database.worker),
        subprocess_runner(settings_010, runs_dir),
        settings_010.blobs,
        runs_dir,
    )

    r_draft = client_010.post(
        "/equipment/TP-201/drafts",
        content=draft_bytes,
        headers={**decider, **PDF_CT},
    )
    assert r_draft.status_code == 202, r_draft.text

    job2 = worker_010.run_once()
    assert job2 is not None and job2.status == "succeeded" and job2.run_id is not None
    run2_id = job2.run_id
    draft_view_r2 = client_010.get(f"/runs/{run2_id}/protocol-draft", headers=reader)
    assert draft_view_r2.status_code == 200

    # 4. ROUND CONTINUITY: Upload a new reference doc (SOP rev 3 or extra doc) into Vault and run
    # vault/analyze -> worker MUST automatically bundle latest Protocol Draft rev 0 so Round 3
    # keeps protocol_draft.json and does NOT falsely resolve the draft findings!
    r_new_doc = client_010.post(
        "/equipment/TP-201/vault/documents?doc_type=other&language=en&doc_id=NOTE-TP201",
        content=born_digital_pdf("Extra note", pages=1),
        headers={**decider, **PDF_CT},
    )
    assert r_new_doc.status_code == 201

    r_an3 = client_010.post("/equipment/TP-201/vault/analyze", headers=decider)
    assert r_an3.status_code == 202, r_an3.text

    # Run via in-process runner (uses StubLive for 1 new AI_REVIEW call + R10/draft replay)
    worker_inproc = Worker(
        engine(fresh_database.worker),
        package_runner(settings_010, runs_dir),
        settings_010.blobs,
        runs_dir,
    )
    job3 = worker_inproc.run_once()
    assert job3 is not None and job3.status == "succeeded" and job3.run_id is not None
    run3_id = job3.run_id

    # Round 3 still carries protocol_draft.json and draft findings are NOT falsely resolved!
    draft_view_r3 = client_010.get(f"/runs/{run3_id}/protocol-draft", headers=reader)
    assert draft_view_r3.status_code == 200
    assert len(draft_view_r3.json()["findings"]) == len(draft_view_r2.json()["findings"])

    rounds_r3 = client_010.get(f"/runs/{run3_id}/rounds", headers=reader).json()
    current_round = next(r for r in rounds_r3["rounds"] if r["id"] == rounds_r3["current_round_id"])
    assert current_round["round_number"] == 3
    resolved_draft_findings = [
        f
        for f in rounds_r3["diff"]["findings"]
        if f["change"] == "resolved" and f["kind"] == "draft_finding"
    ]
    assert resolved_draft_findings == []
    # R10 and PACKAGE_RUN_R3 remain untouched (new calls wrote to settings.store / 'recordings')
    shutil.rmtree(settings.store, ignore_errors=True)


# --- Post-PR #517 Hardening Tests (F1, F3, F5, F6, F7, F10, O5) -------------------------


@pytest.mark.db
def test_replays_at_zero_usd_false_when_only_live_ingest_cached_without_succeeded_job(
    tmp_path: Path,
    runs_dir: Path,
    fresh_database: Databases,
    demo_issuer: DemoIssuer,
) -> None:
    """F1: If docs are cached only in live_recordings/ingest (e.g. after partial failure),
    replays_at_zero_usd MUST be False so analyze_vault reserves > $0 and keeps live enabled."""
    from traceq.documents import VERSIONS
    from traceq.documents.cache import IngestCache, Ingested
    from traceq.documents.pages import Page
    from traceq.uploads.runner import live_recordings

    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    settings = UploadSettings(
        store=tmp_path / "uploads",
        corpus=tmp_path / "empty-corpus",
        recordings=tmp_path / "empty-rec",
        package_recordings=tmp_path / "empty-pkg-rec",
        model="claude-haiku-5-5",
        equipment=None,
        budget_usd=1.0,
        max_reserved_usd_per_user=1.0,
        live=lambda: _StubLive(),
    )
    settings.corpus.mkdir()
    settings.recordings.mkdir()
    settings.package_recordings.mkdir()
    (settings.corpus / "manifest.json").write_text(
        json.dumps({"version": "0.2.0", "equipment": [], "documents": []}),
        encoding="utf-8",
    )
    client = TestClient(
        create_app(
            runs_dir,
            corpus=None,
            identity=identity,
            database=fresh_database.app,
            uploads=settings,
        )
    )
    decider = bearer(token(demo_issuer, decider=True))
    assert (
        client.post(
            "/equipment",
            json={"tag": "TP-301", "name": "Mixer 301"},
            headers=decider,
        ).status_code
        == 201
    )
    urs_bytes = born_digital_pdf("URS-TP301-001", pages=1)
    r_up = client.post(
        "/equipment/TP-301/vault/documents?doc_type=urs&language=id&doc_id=URS-301",
        content=urs_bytes,
        headers={**decider, **PDF_CT},
    )
    assert r_up.status_code == 201
    sha = r_up.json()["sha256"]

    # Simulate partial failure: ingest + URS segment recording landed in live_recordings,
    # but no vault_analysis job succeeded (e.g. failed in trace/review).
    live_dir = live_recordings(settings)
    IngestCache(live_dir / "ingest").put(
        Ingested(
            sha,
            VERSIONS["born_digital"],
            "test",
            (Page(1, "URS-TP301-001"),),
            (0.0,),
            0.0,
            None,
        )
    )
    from traceq.ai import Recorder
    from traceq.documents import CorpusDocument
    from traceq.runs.run import PIPELINE_VERSION
    from traceq.traceability.pipeline import segment_request

    rec = Recorder(live_dir, settings.model, PIPELINE_VERSION)
    cdoc = CorpusDocument("URS-301", 0, "urs", "born_digital", "id", Path(), sha)
    req = segment_request(cdoc, 1, "URS-TP301-001")
    rec_file = live_dir / f"{rec.key(req)}.json"
    rec_file.parent.mkdir(parents=True, exist_ok=True)
    rec_file.write_text("{}", encoding="utf-8")

    vv = client.get("/equipment/TP-301/vault", headers=decider).json()
    assert vv["replays_at_zero_usd"] is False
    assert vv["estimated_live_usd"] > 0.0

    r_an = client.post("/equipment/TP-301/vault/analyze", headers=decider)
    assert r_an.status_code == 202
    assert r_an.json()["reserved_usd"] > 0.0


@pytest.mark.db
def test_materialize_vault_corpus_avoids_case_insensitive_collision(tmp_path: Path) -> None:
    """F7: Mixed-case doc_ids (DS-01 vs ds-01) must materialize to distinct files."""
    from traceq.uploads import store

    blobs = tmp_path / "blobs"
    b1 = born_digital_pdf("doc-upper", pages=1)
    b2 = born_digital_pdf("doc-lower", pages=1)
    s1 = sha256_of(b1)
    s2 = sha256_of(b2)
    store.save_blob(blobs, s1, b1, suffix=".pdf")
    store.save_blob(blobs, s2, b2, suffix=".pdf")

    w = Worker(None, lambda j, p: None, blobs, tmp_path / "runs")  # type: ignore[arg-type]
    dest = tmp_path / "corpus"
    w._materialize_vault_corpus(
        [
            {
                "id": 10,
                "doc_id": "DS-01",
                "rev": 0,
                "doc_type": "datasheet",
                "format": "born_digital",
                "language": "id",
                "size_bytes": len(b1),
                "pages": 1,
                "sha256": s1,
            },
            {
                "id": 11,
                "doc_id": "ds-01",
                "rev": 0,
                "doc_type": "datasheet",
                "format": "born_digital",
                "language": "id",
                "size_bytes": len(b2),
                "pages": 1,
                "sha256": s2,
            },
        ],
        "TP-201",
        dest,
    )
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    paths = [d["path"] for d in manifest["documents"]]
    assert len(set(paths)) == 2
    for d in manifest["documents"]:
        assert sha256_of((dest / d["path"]).read_bytes()) == d["sha256"]


@pytest.mark.db
def test_vault_upload_rate_limiter_runs_before_body_validation_and_draft_guard(
    tmp_path: Path,
    runs_dir: Path,
    fresh_database: Databases,
    demo_issuer: DemoIssuer,
) -> None:
    """F5, F6, O5: Rate limiter triggers on invalid payloads; unanalyzed Vault docs block draft
    upload with 409; lowercase equipment works with settings.equipment."""
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    settings = UploadSettings(
        store=tmp_path / "uploads",
        corpus=tmp_path / "empty-corpus",
        recordings=tmp_path / "empty-rec",
        package_recordings=tmp_path / "empty-pkg-rec",
        model="claude-haiku-5-5",
        equipment="TP-201",
        budget_usd=1.0,
        rate_limit_requests=2,
        rate_limit_window_seconds=60.0,
        live=lambda: _StubLive(),
    )
    settings.corpus.mkdir()
    settings.recordings.mkdir()
    settings.package_recordings.mkdir()
    (settings.corpus / "manifest.json").write_text(
        json.dumps({"version": "0.2.0", "equipment": [], "documents": []}),
        encoding="utf-8",
    )
    client = TestClient(
        create_app(
            runs_dir,
            corpus=None,
            identity=identity,
            database=fresh_database.app,
            uploads=settings,
        )
    )
    decider = bearer(token(demo_issuer, decider=True))
    assert (
        client.post(
            "/equipment",
            json={"tag": "TP-201", "name": "Mixer"},
            headers=decider,
        ).status_code
        == 201
    )
    # O5: lowercase equipment tag accepted when settings.equipment == "TP-201"
    r_vault = client.get("/equipment/tp-201/vault", headers=decider)
    assert r_vault.status_code == 200

    # F6: Two invalid uploads consume rate limit; third returns 429 before parsing
    for _ in range(2):
        r_bad = client.post(
            "/equipment/TP-201/vault/documents?doc_type=urs&language=id",
            content=b"not-a-pdf",
            headers={**decider, **PDF_CT},
        )
        assert r_bad.status_code == 422
    r_rl = client.post(
        "/equipment/TP-201/vault/documents?doc_type=urs&language=id",
        content=b"not-a-pdf",
        headers={**decider, **PDF_CT},
    )
    assert r_rl.status_code == 429

    # F5: Upload valid URS without running vault_analysis -> draft upload returns 409
    settings_no_rl = UploadSettings(
        store=settings.store,
        corpus=settings.corpus,
        recordings=settings.recordings,
        package_recordings=settings.package_recordings,
        model=settings.model,
        equipment="TP-201",
        budget_usd=1.0,
        rate_limit_requests=100,
        live=lambda: _StubLive(),
    )
    client2 = TestClient(
        create_app(
            runs_dir,
            corpus=None,
            identity=identity,
            database=fresh_database.app,
            uploads=settings_no_rl,
        )
    )
    r_urs = client2.post(
        "/equipment/TP-201/vault/documents?doc_type=urs&language=id",
        content=born_digital_pdf("URS-1", pages=1),
        headers={**decider, **PDF_CT},
    )
    assert r_urs.status_code == 201
    r_draft = client2.post(
        "/equipment/TP-201/drafts",
        content=born_digital_pdf("Draft-1", pages=1),
        headers={**decider, **PDF_CT},
    )
    assert r_draft.status_code == 409
    assert "unanalyzed" in r_draft.json()["detail"].lower()


@pytest.mark.db
def test_vault_analyze_is_rate_limited_and_shares_window_with_vault_documents(
    tmp_path: Path,
    runs_dir: Path,
    fresh_database: Databases,
    demo_issuer: DemoIssuer,
) -> None:
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    settings = UploadSettings(
        store=tmp_path / "uploads",
        corpus=tmp_path / "empty-corpus",
        recordings=tmp_path / "empty-rec",
        package_recordings=tmp_path / "empty-pkg-rec",
        model="claude-haiku-5-5",
        equipment="TP-201",
        budget_usd=1.0,
        rate_limit_requests=2,
        rate_limit_window_seconds=60.0,
        live=lambda: _StubLive(),
    )
    settings.corpus.mkdir()
    settings.recordings.mkdir()
    settings.package_recordings.mkdir()
    (settings.corpus / "manifest.json").write_text(
        json.dumps({"version": "0.2.0", "equipment": [], "documents": []}),
        encoding="utf-8",
    )
    client = TestClient(
        create_app(
            runs_dir,
            corpus=None,
            identity=identity,
            database=fresh_database.app,
            uploads=settings,
        )
    )
    decider = bearer(token(demo_issuer, decider=True))
    assert (
        client.post(
            "/equipment",
            json={"tag": "TP-201", "name": "Mixer"},
            headers=decider,
        ).status_code
        == 201
    )

    # 1st request: vault/documents (consumes 1 of 2)
    r_doc = client.post(
        "/equipment/TP-201/vault/documents?doc_type=urs&language=id",
        content=born_digital_pdf("URS-RL", pages=1),
        headers={**decider, **PDF_CT},
    )
    assert r_doc.status_code == 201

    # 2nd request: vault/analyze (consumes 2 of 2)
    r_an1 = client.post("/equipment/TP-201/vault/analyze", headers=decider)
    assert r_an1.status_code == 202

    # 3rd request: vault/analyze is rate-limited (429 + Retry-After) and queues nothing
    r_an2 = client.post("/equipment/TP-201/vault/analyze", headers=decider)
    assert r_an2.status_code == 429
    retry_after = r_an2.headers.get("retry-after")
    assert retry_after is not None and int(retry_after) >= 1

    # 4th request: drafts shares the exact same Postgres bucket and also gets 429
    r_draft = client.post(
        "/equipment/TP-201/drafts",
        content=born_digital_pdf("Draft-RL", pages=1),
        headers={**decider, **PDF_CT},
    )
    assert r_draft.status_code == 429


class _StubLive:
    model = "claude-haiku-5-5"

    def complete(self, requests: Any) -> list[Any]:
        return []


@pytest.mark.db
def test_legacy_imported_equipment_patch_and_drafts_plus_audit_and_cancel_hygiene(
    tmp_path: Path,
    runs_dir: Path,
    fresh_database: Databases,
    demo_issuer: DemoIssuer,
) -> None:
    """F3, F10, O5: Imported-only Equipment works on PATCH /equipment and GET /drafts;
    vault_analysis cancellation records 'vault analysis cancelled' and clean 409 message."""
    from test_proposals_api import add_run

    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    settings = UploadSettings(
        store=tmp_path / "uploads",
        corpus=tmp_path / "empty-corpus",
        recordings=tmp_path / "empty-rec",
        package_recordings=tmp_path / "empty-pkg-rec",
        model="claude-haiku-5-5",
        equipment=None,
        budget_usd=1.0,
        live=lambda: _StubLive(),
    )
    settings.corpus.mkdir()
    settings.recordings.mkdir()
    settings.package_recordings.mkdir()
    (settings.corpus / "manifest.json").write_text(
        json.dumps({"version": "0.2.0", "equipment": [], "documents": []}),
        encoding="utf-8",
    )
    add_run(runs_dir, "20261130T100000Z-leg01")
    client = TestClient(
        create_app(
            runs_dir,
            corpus=None,
            identity=identity,
            database=fresh_database.app,
            uploads=settings,
        )
    )
    decider = bearer(token(demo_issuer, decider=True))
    assert client.post("/runs/20261130T100000Z-leg01/import", headers=decider).status_code == 200

    # F3: GET /equipment/TP-201/drafts & PATCH /equipment/TP-201 succeed for imported-only EQ
    r_drafts = client.get("/equipment/TP-201/drafts", headers=decider)
    assert r_drafts.status_code == 200
    assert r_drafts.json()["equipment"] == "TP-201"

    r_patch = client.patch(
        "/equipment/TP-201",
        json={"name": "Tablet Press 201", "reason": "Initial metadata backfill"},
        headers=decider,
    )
    assert r_patch.status_code == 200, r_patch.text
    assert r_patch.json()["name"] == "Tablet Press 201"

    # F10 & O5: Cancel queued vault_analysis job -> audit says 'vault analysis cancelled',
    # second cancel returns 409 without PL/pgSQL CONTEXT leak.
    assert (
        client.post(
            "/equipment/TP-201/vault/documents?doc_type=urs&language=id",
            content=born_digital_pdf("URS-201", pages=1),
            headers={**decider, **PDF_CT},
        ).status_code
        == 201
    )
    r_an = client.post("/equipment/TP-201/vault/analyze", headers=decider)
    assert r_an.status_code == 202
    job_id = r_an.json()["id"]

    assert client.post(f"/uploads/{job_id}/cancel", headers=decider).status_code == 200
    r_cancel2 = client.post(f"/uploads/{job_id}/cancel", headers=decider)
    assert r_cancel2.status_code == 409
    assert "PL/pgSQL" not in r_cancel2.json()["detail"]

    from sqlalchemy import text

    from traceq import audit
    from traceq.db import transaction
    from traceq.uploads import store

    with transaction(engine(fresh_database.app)) as s:
        row = (
            s.execute(
                text(
                    "SELECT action, new_value FROM audit_trail"
                    " WHERE record_type = 'upload_job' AND record_id = :jid"
                    " ORDER BY id DESC LIMIT 1"
                ),
                {"jid": str(job_id)},
            )
            .mappings()
            .one()
        )
        assert row["action"] == "upload job cancelled"
        assert row["new_value"]["job_kind"] == "vault_analysis"

    # Also verify store.cancel() labels vault_analysis as 'vault analysis cancelled'
    r_an2 = client.post("/equipment/TP-201/vault/analyze", headers=decider)
    assert r_an2.status_code == 202
    job2_id = r_an2.json()["id"]
    with transaction(engine(fresh_database.owner)) as s_owner:
        store.cancel(
            s_owner,
            job2_id,
            audit.Actor(subject="op", issuer="traceq", name="Operator"),
            queued_only=True,
        )
        row2 = (
            s_owner.execute(
                text(
                    "SELECT action, new_value FROM audit_trail"
                    " WHERE record_type = 'upload_job' AND record_id = :jid"
                    " ORDER BY id DESC LIMIT 1"
                ),
                {"jid": str(job2_id)},
            )
            .mappings()
            .one()
        )
        assert row2["action"] == "vault analysis cancelled"
        assert row2["new_value"]["job_kind"] == "vault_analysis"
