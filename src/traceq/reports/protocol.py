"""Approved Protocol snapshot schema and deterministic Typst PDF renderer (Issue #457)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

import typst
from pydantic import BaseModel, ConfigDict

from traceq.reports.pre_review import typesettable
from traceq.traceability.values import (
    ExclusiveRange,
    Number,
    OneOf,
    Present,
    Range,
    ToleranceBand,
)

PROTOCOL_PDF_TEMPLATE_VERSION = "1.1.0"
_TEMPLATE_PATH = Path(__file__).parent / "protocol_v1.typ"

type AcceptanceCriterion = Range | ExclusiveRange | ToleranceBand | Number | OneOf | Present


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProtocolPdfSignatureClaim(_Frozen):
    """Electronic Signature claims embedded in an Approved Protocol PDF (no jti)."""

    record_type: Literal["protocol_submission", "protocol_approval"]
    signature_meaning: Literal["prepared", "approved"]
    content_hash: str
    hash_scheme_version: int
    signer_subject: str
    signer_issuer: str
    signer_name: str
    auth_time: datetime
    signed_at: datetime
    is_demo: bool
    label: str
    hash_verified: bool | None = None
    """``True``: ``content_hash`` equals the frozen submission hash. ``False``: it does not (the
    signature is bound to other content). ``None``: not checked. Same meaning as the web view."""


class ProtocolPdfDraftSource(_Frozen):
    """Pinned Protocol Draft info and step mapping/drop summary for a version 2 copy."""

    doc: str
    rev: int
    sha256: str
    run_id: str
    mapped_steps: tuple[str, ...] = ()
    dropped_steps: tuple[str, ...] = ()


class ProtocolPdfRow(_Frozen):
    """One row of the Approved Protocol PDF in frozen copy order."""

    requirement: str
    text: str
    kind: Literal["vendor_reference", "test_step"]
    source_label: str
    stage_label: str
    witness_required: bool = False
    description: str | None = None
    method: str | None = None
    instrument: str | None = None
    acceptance_text: str | None = None
    evidence: tuple[str, ...] = ()


class ProtocolPdfMissedNumber(_Frozen):
    """One missed requirement number with its disposition and justification."""

    doc: str
    rev: int
    number: str
    page: int
    disposition_kind: str
    justification: str
    decided_by: str


class ProtocolPdfSnapshot(_Frozen):
    """Immutable snapshot rendered into ``protocol_v1.typ``."""

    equipment: str
    run_id: str
    protocol_id: int
    status_label: str = "Disetujui"
    approved_at: datetime
    submitted_at: datetime
    submission_hash: str
    preparer_name: str
    preparer_subject: str
    preparer_issuer: str
    approver_name: str
    approver_subject: str
    approver_issuer: str
    approval_note: str
    prepared_signature: ProtocolPdfSignatureClaim | None = None
    approved_signature: ProtocolPdfSignatureClaim | None = None
    draft_source: ProtocolPdfDraftSource | None = None
    rows: tuple[ProtocolPdfRow, ...] = ()
    missed_numbers: tuple[ProtocolPdfMissedNumber, ...] = ()


def _fmt_num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else str(x)


def format_acceptance(acceptance: AcceptanceCriterion) -> str:
    """Formats a structured Acceptance Criterion into concise Indonesian display text."""
    if isinstance(acceptance, Range):
        if acceptance.min is not None and acceptance.max is not None:
            return f"{_fmt_num(acceptance.min)}–{_fmt_num(acceptance.max)} {acceptance.unit}"
        if acceptance.min is not None:
            return f"≥ {_fmt_num(acceptance.min)} {acceptance.unit}"
        if acceptance.max is not None:
            return f"≤ {_fmt_num(acceptance.max)} {acceptance.unit}"
        return acceptance.unit
    if isinstance(acceptance, ExclusiveRange):
        parts: list[str] = []
        if acceptance.min is not None:
            op = ">" if acceptance.min_exclusive else "≥"
            parts.append(f"{op} {_fmt_num(acceptance.min)}")
        if acceptance.max is not None:
            op = "<" if acceptance.max_exclusive else "≤"
            parts.append(f"{op} {_fmt_num(acceptance.max)}")
        return f"{' '.join(parts)} {acceptance.unit}"
    if isinstance(acceptance, ToleranceBand):
        return (
            f"{_fmt_num(acceptance.nominal)} {acceptance.unit}"
            f" ± {_fmt_num(acceptance.tolerance)} {acceptance.tolerance_unit}"
        )
    if isinstance(acceptance, Number):
        return f"{_fmt_num(acceptance.value)} {acceptance.unit}"
    if isinstance(acceptance, OneOf):
        return " / ".join(acceptance.allowed)
    return "Harus ada"


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return typesettable(value)
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in cast(dict[str, Any], value).items()}
    if isinstance(value, list | tuple):
        return [_scrub(v) for v in cast(list[Any], value)]
    return value


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def render_protocol_pdf(snapshot: ProtocolPdfSnapshot) -> bytes:
    """Compiles the Indonesian Approved Protocol PDF deterministically from ``snapshot``.

    Uses Typst built-in fonts only (``ignore_system_fonts=True``) and pins ``timestamp`` to
    ``snapshot.approved_at`` (UTC) so re-rendering the same snapshot yields byte-identical PDFs.
    Raises ``RuntimeError`` if Typst emits any compiler warning.
    """
    payload = _canonical_json(_scrub(snapshot.model_dump(mode="json")))
    ts = snapshot.approved_at
    ts = (ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)).replace(
        microsecond=0
    )
    pdf_bytes, warnings = typst.compile_with_warnings(
        _TEMPLATE_PATH,
        ignore_system_fonts=True,
        sys_inputs={"snapshot": payload},
        timestamp=ts,
    )
    if warnings:
        messages = "; ".join(str(w) for w in warnings)
        raise RuntimeError(f"Typst emitted warnings during protocol PDF compilation: {messages}")
    return pdf_bytes
