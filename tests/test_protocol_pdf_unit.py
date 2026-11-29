"""Unit tests for deterministic Approved Protocol PDF renderer (protocol_v1.typ)."""

from __future__ import annotations

import io
from datetime import UTC, datetime

import pypdfium2 as pdfium

from traceq.reports import (
    PROTOCOL_PDF_TEMPLATE_VERSION,
    ProtocolPdfDraftSource,
    ProtocolPdfMissedNumber,
    ProtocolPdfRow,
    ProtocolPdfSignatureClaim,
    ProtocolPdfSnapshot,
    format_acceptance,
    render_protocol_pdf,
)
from traceq.traceability.values import (
    ExclusiveRange,
    Number,
    OneOf,
    Present,
    Range,
    ToleranceBand,
)

_T_SUB = datetime(2026, 11, 20, 9, 0, 0, tzinfo=UTC)
_T_APP = datetime(2026, 11, 20, 10, 30, 0, tzinfo=UTC)


def _pdf_text(pdf: bytes) -> str:
    doc = pdfium.PdfDocument(io.BytesIO(pdf))
    pages = [doc[i].get_textpage().get_text_bounded() for i in range(len(doc))]
    return " ".join(" ".join(pages).split())


def test_format_acceptance_all_six_shapes() -> None:
    assert format_acceptance(Range(min=20.0, max=70.0, unit="rpm")) == "20–70 rpm"
    assert format_acceptance(Range(min=10.0, max=None, unit="kN")) == "≥ 10 kN"
    assert format_acceptance(Range(min=None, max=2.5, unit="s")) == "≤ 2.5 s"
    assert (
        format_acceptance(
            ExclusiveRange(min=None, max=0.8, min_exclusive=False, max_exclusive=True, unit="µm")
        )
        == "< 0.8 µm"
    )
    assert (
        format_acceptance(
            ExclusiveRange(min=1.0, max=5.0, min_exclusive=True, max_exclusive=False, unit="bar")
        )
        == "> 1 ≤ 5 bar"
    )
    assert (
        format_acceptance(
            ToleranceBand(nominal=380.0, tolerance=10.0, tolerance_unit="%", unit="V")
        )
        == "380 V ± 10 %"
    )
    assert format_acceptance(Number(value=4.5, unit="mm")) == "4.5 mm"
    assert format_acceptance(OneOf(allowed=("Pass", "OK"))) == "Pass / OK"
    assert format_acceptance(Present()) == "Harus ada"


def _sample_v1_snapshot() -> ProtocolPdfSnapshot:
    sub_hash = "a" * 64
    esig_label = (
        "Electronic Signature — designed for 21 CFR Part 11, CPOB Annex 7, "
        "and draft EU GMP Annex 11 (2025), not validated (ADR 0007)"
    )
    return ProtocolPdfSnapshot(
        equipment="TP-201",
        run_id="run-v1",
        protocol_id=7,
        approved_at=_T_APP,
        submitted_at=_T_SUB,
        submission_hash=sub_hash,
        preparer_name="Ayu Kartika Sari",
        preparer_subject="demo-0001",
        preparer_issuer="https://issuer.local",
        approver_name="Dewi Anggraini Lestari",
        approver_subject="demo-0004",
        approver_issuer="https://issuer.local",
        approval_note=esig_label,
        prepared_signature=ProtocolPdfSignatureClaim(
            record_type="protocol_submission",
            signature_meaning="prepared",
            content_hash=sub_hash,
            hash_scheme_version=1,
            signer_subject="demo-0001",
            signer_issuer="https://issuer.local",
            signer_name="Ayu Kartika Sari",
            auth_time=_T_SUB,
            signed_at=_T_SUB,
            is_demo=False,
            label=esig_label,
        ),
        approved_signature=ProtocolPdfSignatureClaim(
            record_type="protocol_approval",
            signature_meaning="approved",
            content_hash=sub_hash,
            hash_scheme_version=1,
            signer_subject="demo-0004",
            signer_issuer="https://issuer.local",
            signer_name="Dewi Anggraini Lestari",
            auth_time=_T_APP,
            signed_at=_T_APP,
            is_demo=False,
            label=esig_label,
        ),
        rows=(
            ProtocolPdfRow(
                requirement="URS-TP201-002",
                text="Kecepatan turret dapat diatur 20-70 rpm.",
                kind="test_step",
                source_label="Rancangan TraceQ",
                stage_label="OQ",
                witness_required=True,
                description="Verifikasi kecepatan turret.",
                method="Atur kecepatan 20 dan 70 rpm, baca takometer.",
                instrument="TACH-07",
                acceptance_text="20–70 rpm",
            ),
            ProtocolPdfRow(
                requirement="URS-TP201-010",
                text="Sertifikat kalibrasi pabrik tersedia.",
                kind="vendor_reference",
                source_label="Referensi Vendor",
                stage_label="Referensi Vendor",
                witness_required=False,
                evidence=("FAT-TP201-M rev 0, langkah FAT-M-02",),
            ),
        ),
        missed_numbers=(
            ProtocolPdfMissedNumber(
                doc="URS-TP201",
                rev=0,
                number="URS-TP201-004",
                page=2,
                disposition_kind="Persyaratan yang tidak diuji protokol ini",
                justification="Diuji pada protokol utilitas terpisah.",
                decided_by="Ayu Kartika Sari",
            ),
        ),
    )


def test_render_protocol_pdf_v1_and_v2_are_deterministic_and_complete() -> None:
    assert PROTOCOL_PDF_TEMPLATE_VERSION == "1.1.0"

    v1_snap = _sample_v1_snapshot()
    pdf1_a = render_protocol_pdf(v1_snap)
    pdf1_b = render_protocol_pdf(v1_snap)
    assert pdf1_a.startswith(b"%PDF-")
    assert pdf1_a == pdf1_b

    text_v1 = _pdf_text(pdf1_a)
    assert "TP-201" in text_v1
    assert "Disetujui" in text_v1
    assert "URS-TP201-002" in text_v1
    assert "Rancangan TraceQ" in text_v1
    assert "Referensi Vendor" in text_v1
    assert "20–70 rpm" in text_v1
    assert "URS-TP201-004" in text_v1
    assert "CPOB 2024 Bab 10.1" in text_v1
    assert "Blok Tanda Tangan & Batasan (ADR 0007)" in text_v1
    assert "catatan tanda tangan di TraceQ" in text_v1
    assert "#245" not in text_v1
    assert "Disusun oleh" in text_v1
    assert "Ditinjau oleh" in text_v1
    assert "Disetujui oleh" in text_v1

    v2_snap = v1_snap.model_copy(
        update={
            "run_id": "run-v2",
            "draft_source": ProtocolPdfDraftSource(
                doc="OQ-TP201",
                rev=2,
                sha256="c" * 64,
                run_id="run-v2",
                mapped_steps=("OQ-40 -> URS-TP201-010 (dipetakan oleh Ayu Kartika Sari)",),
                dropped_steps=("OQ-50: dibuang pemeriksaan kutipan (quote not on page)",),
            ),
            "rows": (
                ProtocolPdfRow(
                    requirement="URS-TP201-002",
                    text="Kecepatan turret dapat diatur 20-70 rpm.",
                    kind="test_step",
                    source_label="Draf",
                    stage_label="OQ",
                    witness_required=False,
                    description="Uji kecepatan turret dari draf.",
                    method="Jalankan 20-70 rpm.",
                    instrument="TACH-07",
                    acceptance_text="20–70 rpm",
                ),
                ProtocolPdfRow(
                    requirement="URS-TP201-026",
                    text="Tombol darurat menghentikan mesin.",
                    kind="test_step",
                    source_label="Ditulis orang",
                    stage_label="IQ",
                    witness_required=True,
                    description="Tekan tombol darurat.",
                    method="Ukur waktu berhenti.",
                    instrument="Stopwatch",
                    acceptance_text="≤ 2 s",
                ),
            ),
        }
    )
    pdf2_a = render_protocol_pdf(v2_snap)
    pdf2_b = render_protocol_pdf(v2_snap)
    assert pdf2_a.startswith(b"%PDF-")
    assert pdf2_a == pdf2_b
    assert pdf2_a != pdf1_a

    text_v2 = _pdf_text(pdf2_a)
    assert "OQ-TP201" in text_v2
    assert "Draf" in text_v2
    assert "Ditulis orang" in text_v2
    assert "OQ-40" in text_v2
    assert "OQ-50" in text_v2
    assert "dev only" in text_v2
    assert "#245" in text_v2


def test_pdf_prints_whether_each_signature_hash_matches_the_submission() -> None:
    base = _sample_v1_snapshot()
    prepared_claim = base.prepared_signature
    approved_claim = base.approved_signature
    assert prepared_claim is not None
    assert approved_claim is not None

    def with_flags(prepared: bool | None, approved: bool | None) -> ProtocolPdfSnapshot:
        return base.model_copy(
            update={
                "prepared_signature": prepared_claim.model_copy(update={"hash_verified": prepared}),
                "approved_signature": approved_claim.model_copy(update={"hash_verified": approved}),
            }
        )

    ok = _pdf_text(render_protocol_pdf(with_flags(True, True)))
    assert ok.count("Hash cocok") == 2
    assert "Hash tidak cocok" not in ok

    bad = _pdf_text(render_protocol_pdf(with_flags(False, True)))
    assert bad.count("Hash tidak cocok") == 1
    assert bad.count("Hash cocok") == 1

    unchecked = _pdf_text(render_protocol_pdf(with_flags(None, None)))
    assert "Hash cocok" not in unchecked
    assert "Hash tidak cocok" not in unchecked
