"""Integration tests for Equipment & Vault API, unified analysis worker, Round Continuity, and
Vault citation serving (Slice 2, ticket #510)."""

from __future__ import annotations

import hashlib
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
R10 = ROOT / "recordings" / "haiku-r10"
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

    settings = UploadSettings(
        store=tmp_path / "uploads",
        corpus=empty_corpus,
        recordings=R10,
        package_recordings=PACKAGE_RUN_R3,
        model="claude-haiku-5-5",
        equipment=None,
        budget_usd=0.50,
        max_reserved_usd_per_user=0.50,
        live=StubLive,
    )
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

    # Populate TP-201 in Vault from corpus-0.1.1 manifest using placeholder PDF/XLSX bytes whose
    # SHA-256 matches the manifest for ingest-cached replay, PLUS real bytes on disk in blobs
    # Wait: Corpus.load reads from IngestCache (R10/ingest) without opening disk files when cached,
    # while GET /runs/{id}/documents/{doc_id}/{rev} hashes the blob bytes!
    # Let's check if dist/t0-2026-06-01 has exact corpus-0.1.1 bytes!
    dist_corpus = ROOT / "dist" / "t0-2026-06-01"
    manifest_011 = json.loads(CORPUS_011_MANIFEST.read_text(encoding="utf-8"))
    tp201_docs = [d for d in manifest_011["documents"] if d["equipment"] == "TP-201"]

    assert (
        client.post(
            "/equipment", headers=decider, json={"tag": "TP-201", "name": "Tablet Press 201"}
        ).status_code
        == 201
    )

    from traceq.uploads import store as upload_store

    with transaction(engine(fresh_database.app)) as session:
        from sqlalchemy import text

        for d in tp201_docs:
            src_file = dist_corpus / d["path"]
            raw = src_file.read_bytes()
            assert hashlib.sha256(raw).hexdigest() == d["sha256"]
            ext = ".xlsx" if d["format"] == "xlsx" else ".pdf"
            upload_store.save_blob(settings.blobs, d["sha256"], raw, suffix=ext)
            pages = int(d.get("pages") or d.get("sheets") or 1)
            scope = "site" if d["type"] in ("vmp", "sop") else "equipment"
            session.execute(
                text(
                    "INSERT INTO vault_documents "
                    "(equipment, doc_id, rev, doc_type, format, language, scope, sha256, "
                    "size_bytes, pages, subject, issuer, name) VALUES "
                    "('TP-201', :doc_id, :rev, :dtype, :fmt, :lang, :scope, :sha, "
                    ":sz, :pg, 'demo-0001', :iss, 'Ayu Kartika Sari')"
                ),
                {
                    "doc_id": d["doc_id"],
                    "rev": d["rev"],
                    "dtype": d["type"],
                    "fmt": d["format"],
                    "lang": d["language"],
                    "scope": scope,
                    "sha": d["sha256"],
                    "sz": len(raw),
                    "pg": pages,
                    "iss": demo_issuer.url,
                },
            )

    # 1. Vault shows replays_at_zero_usd == True (recorded in R10, including superseded URS rev 0!)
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

    # 3. Upload external Protocol Draft rev 0 onto Vault-backed TP-201 ($0 replay)
    dist_pkg = ROOT / "dist" / "TP-201-OQ-draft"
    pkg_manifest = json.loads((dist_pkg / "manifest.json").read_text(encoding="utf-8"))
    rev0_entry = next(d for d in pkg_manifest["documents"] if d["rev"] == 0)
    draft_pdf_path = dist_pkg / Path(rev0_entry["path"]).name
    draft_bytes = draft_pdf_path.read_bytes()
    assert sha256_of(draft_bytes) == rev0_entry["sha256"]

    settings_010 = UploadSettings(
        store=settings.store,
        corpus=empty_corpus,
        recordings=R10,
        package_recordings=PACKAGE_RUN_R3,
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
    assert r_draft.json()["reserved_usd"] == 0.0

    job2 = worker_010.run_once()
    assert job2 is not None and job2.status == "succeeded" and job2.run_id is not None
    run2_id = job2.run_id
    draft_view_r2 = client_010.get(f"/runs/{run2_id}/protocol-draft", headers=reader)
    assert draft_view_r2.status_code == 200
    assert len(draft_view_r2.json()["findings"]) > 0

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
