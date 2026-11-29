"""Qualification Report snapshot schema and deterministic Typst PDF renderer (Step 7, #326)."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal, cast

import typst
from pydantic import BaseModel, ConfigDict

from traceq.reports.pre_review import typesettable

QUALIFICATION_TEMPLATE_VERSION_V1 = "1.0.0"
QUALIFICATION_TEMPLATE_VERSION_V2 = "2.0.0"
QUALIFICATION_TEMPLATE_VERSION = "3.0.0"
QUALIFICATION_APPROVAL_NOTE = "a recorded status, not an Electronic Signature"
_TEMPLATE_V1_PATH = Path(__file__).parent / "qualification_report_v1.typ"
_TEMPLATE_V2_PATH = Path(__file__).parent / "qualification_report_v2.typ"
_TEMPLATE_V3_PATH = Path(__file__).parent / "qualification_report_v3.typ"
_TEMPLATE_PATHS = {
    QUALIFICATION_TEMPLATE_VERSION_V1: _TEMPLATE_V1_PATH,
    QUALIFICATION_TEMPLATE_VERSION_V2: _TEMPLATE_V2_PATH,
    QUALIFICATION_TEMPLATE_VERSION: _TEMPLATE_V3_PATH,
}
QUALIFICATION_TEMPLATE_VERSIONS: tuple[str, ...] = tuple(_TEMPLATE_PATHS)

type TechnicalConclusion = Literal["qualified", "qualified_with_deviations", "not_qualified"]


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class QualificationCounts(_Frozen):
    iq_total: int
    iq_passed: int
    iq_failed: int
    oq_total: int
    oq_passed: int
    oq_failed: int
    unsplit_total: int
    unsplit_passed: int
    unsplit_failed: int
    vendor_reference_count: int
    total_rows: int
    total_deviations: int


class QualificationReportRow(_Frozen):
    requirement: str
    text: str
    kind: Literal["vendor_reference", "test_step"]
    stage_label: str
    witness_required: bool = False
    latest_verdict: str | None = None
    attempt_count: int = 0
    witness_names: tuple[str, ...] = ()


class QualificationReportRowV3(QualificationReportRow):
    """Enriched row for Qualification Report v3.0.0."""

    acceptance_text: str | None = None
    observed_text: str | None = None
    instruments: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()


class QualificationReportDeviation(_Frozen):
    deviation_number: int
    requirement: str | None = None
    cause: str
    deviation_class: str | None = None
    status: str
    description: str


class QualificationReportDeviationV3(QualificationReportDeviation):
    """Enriched deviation for Qualification Report v3.0.0."""

    investigation_root_cause: str | None = None
    capa: str | None = None


class SignatureSnapshotClaim(_Frozen):
    """Electronic Signature claims embedded in a v2/v3 Qualification Report snapshot (no jti)."""

    record_type: Literal["qualification_report"]
    signature_meaning: Literal["approved"]
    content_hash: str
    hash_scheme_version: int
    signer_subject: str
    signer_issuer: str
    signer_name: str
    auth_time: datetime
    signed_at: datetime
    is_demo: bool
    label: str


class QualificationReportSnapshotV1(_Frozen):
    generated_at: datetime
    equipment: str
    run_id: str
    protocol_id: int
    execution_id: int
    revision_number: int
    protocol_submission_hash: str
    execution_copy_hash: str
    completed_at: datetime
    completer_name: str
    approver_name: str
    approver_subject: str
    approver_issuer: str
    approval_note: str
    technical_conclusion: TechnicalConclusion
    conclusion_note: str | None = None
    next_requalification_date: date | None = None
    counts: QualificationCounts
    rows: tuple[QualificationReportRow, ...] = ()
    deviations: tuple[QualificationReportDeviation, ...] = ()


class QualificationReportSnapshotV2(_Frozen):
    """Frozen v2.0.0 snapshot schema so stored v2 exports remain byte-reproducible."""

    generated_at: datetime
    equipment: str
    run_id: str
    protocol_id: int
    execution_id: int
    revision_number: int
    protocol_submission_hash: str
    execution_copy_hash: str
    completed_at: datetime
    completer_name: str
    approver_name: str
    approver_subject: str
    approver_issuer: str
    approval_note: str
    technical_conclusion: TechnicalConclusion
    conclusion_note: str | None = None
    next_requalification_date: date | None = None
    counts: QualificationCounts
    rows: tuple[QualificationReportRow, ...] = ()
    deviations: tuple[QualificationReportDeviation, ...] = ()
    electronic_signature: SignatureSnapshotClaim | None = None


class QualificationReportSnapshot(_Frozen):
    """Current v3.0.0 Qualification Report snapshot schema."""

    generated_at: datetime
    equipment: str
    run_id: str
    protocol_id: int
    execution_id: int
    revision_number: int
    protocol_submission_hash: str
    execution_copy_hash: str
    completed_at: datetime
    completer_name: str
    approver_name: str
    approver_subject: str
    approver_issuer: str
    approval_note: str
    technical_conclusion: TechnicalConclusion
    conclusion_note: str | None = None
    next_requalification_date: date | None = None
    counts: QualificationCounts
    rows: tuple[QualificationReportRowV3, ...] = ()
    deviations: tuple[QualificationReportDeviationV3, ...] = ()
    electronic_signature: SignatureSnapshotClaim | None = None


type AnyQualificationSnapshot = (
    QualificationReportSnapshot | QualificationReportSnapshotV2 | QualificationReportSnapshotV1
)


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return typesettable(value)
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in cast(dict[str, Any], value).items()}
    if isinstance(value, list | tuple):
        return [_scrub(v) for v in cast(list[Any], value)]
    return value


def typesettable_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """``payload`` with every text typesettable, as ``typesettable_qualification_snapshot`` does
    the snapshot. The v3 signed ``content_hash`` is the digest of this, so what is signed is what
    the PDF prints."""
    return cast(dict[str, Any], _scrub(payload))


def typesettable_qualification_snapshot(
    snapshot: QualificationReportSnapshot,
) -> QualificationReportSnapshot:
    """The v3 snapshot with every text typesettable. Built before it is hashed and stored, so the
    hash covers the text the PDF prints. v1 and v2 snapshots are stored as they were and render
    unscrubbed (their frozen templates and hashes are unchanged); a v3 snapshot stored without
    this is scrubbed only when rendered."""
    return QualificationReportSnapshot.model_validate(_scrub(snapshot.model_dump(mode="python")))


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def qualification_snapshot_hash(snapshot: AnyQualificationSnapshot) -> str:
    """Returns the SHA-256 hex digest of the canonical JSON of ``snapshot``."""
    raw = _canonical_json(snapshot.model_dump(mode="json")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def parse_qualification_snapshot(
    data: Any, template_version: str = QUALIFICATION_TEMPLATE_VERSION
) -> AnyQualificationSnapshot:
    """Deserialize a stored Qualification Report snapshot according to ``template_version``."""
    if template_version == QUALIFICATION_TEMPLATE_VERSION_V1:
        return QualificationReportSnapshotV1.model_validate(data)
    if template_version == QUALIFICATION_TEMPLATE_VERSION_V2:
        return QualificationReportSnapshotV2.model_validate(data)
    if template_version == QUALIFICATION_TEMPLATE_VERSION:
        return QualificationReportSnapshot.model_validate(data)
    raise ValueError(f"unsupported qualification report template_version: {template_version!r}")


def render_qualification_pdf(
    snapshot: AnyQualificationSnapshot,
    *,
    template_version: str | None = None,
) -> bytes:
    """Compiles the Indonesian Qualification Report PDF deterministically from ``snapshot``.

    Dispatches to v1, v2, or v3 template according to ``template_version`` (defaults to v1 for
    ``QualificationReportSnapshotV1``, v2 for ``QualificationReportSnapshotV2``, otherwise
    ``QUALIFICATION_TEMPLATE_VERSION``).
    Uses Typst built-in fonts only (``ignore_system_fonts=True``) and pins ``timestamp`` to
    ``snapshot.generated_at`` so re-rendering the same snapshot yields byte-identical PDFs.
    Raises ``RuntimeError`` if Typst emits any compiler warning.
    """
    version = template_version or (
        QUALIFICATION_TEMPLATE_VERSION_V1
        if isinstance(snapshot, QualificationReportSnapshotV1)
        else QUALIFICATION_TEMPLATE_VERSION_V2
        if isinstance(snapshot, QualificationReportSnapshotV2)
        else QUALIFICATION_TEMPLATE_VERSION
    )
    template_path = _TEMPLATE_PATHS.get(version)
    if template_path is None:
        raise ValueError(f"unsupported qualification report template_version: {version!r}")
    raw_json = snapshot.model_dump(mode="json")
    payload = _canonical_json(
        _scrub(raw_json) if version == QUALIFICATION_TEMPLATE_VERSION else raw_json
    )
    ts = snapshot.generated_at
    ts = ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
    if version == QUALIFICATION_TEMPLATE_VERSION:
        # Only v3 truncates: v1/v2 exports already stored must keep re-rendering byte-identically.
        ts = ts.replace(microsecond=0)
    pdf_bytes, warnings = typst.compile_with_warnings(
        template_path,
        ignore_system_fonts=True,
        sys_inputs={"snapshot": payload},
        timestamp=ts,
    )
    if warnings:
        messages = "; ".join(str(w) for w in warnings)
        raise RuntimeError(
            f"Typst emitted warnings during qualification report compilation: {messages}"
        )
    return pdf_bytes
