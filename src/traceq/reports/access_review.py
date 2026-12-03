"""Periodic User-Access Review snapshot schema and deterministic Typst PDF renderer (#547).

Zero database imports (ADR 0008). Reuses ``typesettable``, ``TYPST_VERSION``, and
``typesettable_payload`` from the reports package.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

import typst
from pydantic import BaseModel, ConfigDict

from traceq.reports.pre_review import TYPST_VERSION, typesettable
from traceq.reports.qualification import typesettable_payload

ACCESS_REVIEW_TEMPLATE_VERSION = "1.0.0"
_TEMPLATE_V1_PATH = Path(__file__).parent / "access_review_report_v1.typ"
_TEMPLATE_PATHS = {
    ACCESS_REVIEW_TEMPLATE_VERSION: _TEMPLATE_V1_PATH,
}
ACCESS_REVIEW_TEMPLATE_VERSIONS: tuple[str, ...] = tuple(_TEMPLATE_PATHS)


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AccessReviewSignatureClaim(_Frozen):
    """Electronic Signature claims embedded in an Access Review snapshot (no jti)."""

    record_type: Literal["access_review"]
    signature_meaning: Literal["reviewed"]
    content_hash: str
    hash_scheme_version: int
    signer_subject: str
    signer_issuer: str
    signer_name: str
    auth_time: datetime
    signed_at: datetime
    is_demo: bool
    label: str


class AccessReviewRosterSummary(_Frozen):
    """Metadata and staleness posture for an attached provider-agnostic IdP roster JSON."""

    issuer: str
    exported_at: datetime
    roster_sha256: str
    user_count: int
    stale: bool
    stale_reason: str | None = None


class AccessReviewPrincipalEntry(_Frozen):
    """Observed TraceQ roles, activity counts, and IdP reconciliation flags for one human actor."""

    subject: str
    issuer: str
    display_name: str
    observed_roles: tuple[str, ...] = ()
    idp_roles: tuple[str, ...] | None = None
    idp_enabled: bool | None = None
    in_idp_roster: bool = False
    audit_actions: int
    signatures_oidc: int
    signatures_demo: int
    first_seen: datetime | None = None
    last_seen: datetime | None = None
    dormant: bool = False
    disabled_with_activity: bool = False
    role_mismatch: bool = False
    unmatched_in_roster: bool = False


class AccessReviewSodFinding(_Frozen):
    """One Separation-of-Duties conflict finding for a human principal."""

    subject: str
    issuer: str
    display_name: str
    conflict_kind: Literal["simultaneous", "in_period_role_change"]
    role_a: str
    role_b: str
    source: Literal["jwt_observation", "idp_roster", "jwt_and_idp_roster"]
    first_detected_at: datetime | None = None
    last_detected_at: datetime | None = None


class AccessReviewSystemActorEntry(_Frozen):
    """Activity summary for a non-human system or CLI actor."""

    subject: str
    issuer: str
    display_name: str
    audit_actions: int
    first_seen: datetime | None = None
    last_seen: datetime | None = None


class AccessReviewCounts(_Frozen):
    """Summary counts across the reviewed period."""

    human_principals: int
    system_actors: int
    simultaneous_sod_conflicts: int
    role_change_sod_conflicts: int
    dormant_principals: int
    disabled_with_activity: int
    role_mismatches: int
    unmatched_in_roster: int
    total_audit_actions: int
    total_signatures_oidc: int
    total_signatures_demo: int


class AccessReviewSnapshot(_Frozen):
    """Immutable v1.0.0 Periodic User-Access Review snapshot."""

    generated_at: datetime
    from_at: datetime
    to_at: datetime
    reviewer_name: str
    reviewer_subject: str
    reviewer_issuer: str
    review_note: str | None = None
    approval_note: str
    reconciliation_posture: str
    roster: AccessReviewRosterSummary | None = None
    counts: AccessReviewCounts
    principals: tuple[AccessReviewPrincipalEntry, ...] = ()
    sod_findings: tuple[AccessReviewSodFinding, ...] = ()
    system_actors: tuple[AccessReviewSystemActorEntry, ...] = ()
    electronic_signature: AccessReviewSignatureClaim | None = None


def _scrub(value: Any) -> Any:
    if isinstance(value, str):
        return typesettable(value)
    if isinstance(value, dict):
        return {k: _scrub(v) for k, v in cast(dict[str, Any], value).items()}
    if isinstance(value, list | tuple):
        return [_scrub(v) for v in cast(list[Any], value)]
    return value


def typesettable_access_review_snapshot(snapshot: AccessReviewSnapshot) -> AccessReviewSnapshot:
    """Scrub all text fields with ``typesettable`` before hashing, storing, and rendering."""
    return AccessReviewSnapshot.model_validate(_scrub(snapshot.model_dump(mode="python")))


def _canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def access_review_snapshot_hash(snapshot: AccessReviewSnapshot) -> str:
    """Return the SHA-256 hex digest of the canonical JSON of ``snapshot``."""
    raw = _canonical_json(snapshot.model_dump(mode="json")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def parse_access_review_snapshot(
    data: Any, template_version: str = ACCESS_REVIEW_TEMPLATE_VERSION
) -> AccessReviewSnapshot:
    """Deserialize a stored Access Review snapshot according to ``template_version``."""
    if template_version == ACCESS_REVIEW_TEMPLATE_VERSION:
        return AccessReviewSnapshot.model_validate(data)
    raise ValueError(f"unsupported access review template_version: {template_version!r}")


def render_access_review_pdf(
    snapshot: AccessReviewSnapshot,
    *,
    template_version: str | None = None,
) -> bytes:
    """Compile the deterministic Indonesian Periodic User-Access Review PDF via Typst."""
    version = template_version or ACCESS_REVIEW_TEMPLATE_VERSION
    template_path = _TEMPLATE_PATHS.get(version)
    if template_path is None:
        raise ValueError(f"unsupported access review template_version: {version!r}")
    payload = _canonical_json(typesettable_payload(snapshot.model_dump(mode="json")))
    ts = snapshot.generated_at
    ts = ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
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
            f"Typst emitted warnings during access review report compilation: {messages}"
        )
    return pdf_bytes


__all__ = [
    "ACCESS_REVIEW_TEMPLATE_VERSION",
    "ACCESS_REVIEW_TEMPLATE_VERSIONS",
    "TYPST_VERSION",
    "AccessReviewCounts",
    "AccessReviewPrincipalEntry",
    "AccessReviewRosterSummary",
    "AccessReviewSignatureClaim",
    "AccessReviewSnapshot",
    "AccessReviewSodFinding",
    "AccessReviewSystemActorEntry",
    "access_review_snapshot_hash",
    "parse_access_review_snapshot",
    "render_access_review_pdf",
    "typesettable_access_review_snapshot",
]
