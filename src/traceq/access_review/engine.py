"""Periodic User-Access Review engine: activity compilation, SoD checks & signing (#547)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from sqlalchemy import RowMapping, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from traceq import audit
from traceq.access_review.roster import (
    ROSTER_STALE_HOURS,
    IdpRoster,
    IdpRosterUser,
    prepare_idp_roster,
)
from traceq.db.report_exports import REPORT_EXPORTS
from traceq.identity import (
    APPROVING_ROLE,
    DECIDING_ROLE,
    EXECUTING_ROLE,
    WITNESSING_ROLE,
)
from traceq.proposals.keys import digest
from traceq.reports import (
    ACCESS_REVIEW_TEMPLATE_VERSION,
    ACCESS_REVIEW_TEMPLATE_VERSIONS,
    TYPST_VERSION,
    AccessReviewCounts,
    AccessReviewPrincipalEntry,
    AccessReviewRosterSummary,
    AccessReviewSignatureClaim,
    AccessReviewSnapshot,
    AccessReviewSodFinding,
    AccessReviewSystemActorEntry,
    access_review_snapshot_hash,
    check_rendered_pdf,
    check_template_supported,
    parse_access_review_snapshot,
    render_access_review_pdf,
    typesettable_access_review_snapshot,
    typesettable_payload,
)

SYSTEM_ISSUERS: frozenset[str] = frozenset({"traceq", "traceq-cli"})

SOD_CONFLICT_PAIRS: tuple[tuple[str, str], ...] = (
    (DECIDING_ROLE, APPROVING_ROLE),
    (EXECUTING_ROLE, WITNESSING_ROLE),
    (EXECUTING_ROLE, APPROVING_ROLE),
    (WITNESSING_ROLE, APPROVING_ROLE),
)


class Refused(ValueError):
    """Input validation failed for Access Review preview or signing (422)."""


class Conflict(Exception):
    """Hash or state conflict during Access Review signing (409)."""


class NotFound(Exception):
    """Access Review export not found (404)."""


@dataclass(frozen=True)
class AccessReviewPreview:
    from_at: datetime
    to_at: datetime
    review_note: str | None
    reconciliation_posture: str
    roster: AccessReviewRosterSummary | None
    counts: AccessReviewCounts
    principals: tuple[AccessReviewPrincipalEntry, ...]
    sod_findings: tuple[AccessReviewSodFinding, ...]
    system_actors: tuple[AccessReviewSystemActorEntry, ...]
    content_hash: str
    substance_payload: dict[str, Any]


@dataclass(frozen=True)
class AccessReviewExport:
    id: int
    at: datetime
    actor: audit.Actor
    from_at: datetime
    to_at: datetime
    review_note: str | None
    reconciliation_posture: str
    roster: AccessReviewRosterSummary | None
    counts: AccessReviewCounts
    principals: tuple[AccessReviewPrincipalEntry, ...]
    sod_findings: tuple[AccessReviewSodFinding, ...]
    system_actors: tuple[AccessReviewSystemActorEntry, ...]
    snapshot_hash: str
    pdf_sha256: str
    template_version: str
    typst_version: str
    recomputed_snapshot_hash: str
    claimed_content_hash: str | None
    approval_note: str


def _empty_observations() -> list[tuple[datetime, frozenset[str]]]:
    return []


def _empty_role_set() -> set[str]:
    return set()


@dataclass
class _HumanBucket:
    issuer: str
    subject: str
    display_name: str
    observations: list[tuple[datetime, frozenset[str]]] = field(default_factory=_empty_observations)
    latest_obs_roles: tuple[str, ...] = ()
    observed_roles_union: set[str] = field(default_factory=_empty_role_set)
    audit_actions: int = 0
    signatures_oidc: int = 0
    signatures_demo: int = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None

    def touch(self, at: datetime, name: str | None = None) -> None:
        if name:
            self.display_name = name
        if self.first_seen is None or at < self.first_seen:
            self.first_seen = at
        if self.last_seen is None or at > self.last_seen:
            self.last_seen = at


@dataclass
class _SystemBucket:
    issuer: str
    subject: str
    display_name: str
    audit_actions: int = 0
    first_seen: datetime | None = None
    last_seen: datetime | None = None

    def touch(self, at: datetime, name: str) -> None:
        self.display_name = name
        self.audit_actions += 1
        if self.first_seen is None or at < self.first_seen:
            self.first_seen = at
        if self.last_seen is None or at > self.last_seen:
            self.last_seen = at


def _normalize_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _db_now_utc(session: Session) -> datetime:
    raw: Any = session.execute(select(text("clock_timestamp()"))).scalar_one()
    return _normalize_utc(cast(datetime, raw))


def _evaluate_sod(
    *,
    issuer: str,
    subject: str,
    display_name: str,
    observations: list[tuple[datetime, frozenset[str]]],
    idp_roles: tuple[str, ...] | None,
    roster_exported_at: datetime | None,
) -> list[AccessReviewSodFinding]:
    findings: list[AccessReviewSodFinding] = []
    idp_role_set: frozenset[str] = frozenset(idp_roles) if idp_roles is not None else frozenset()

    for role_a, role_b in SOD_CONFLICT_PAIRS:
        sim_obs_times = [at for at, roles in observations if role_a in roles and role_b in roles]
        sim_idp = role_a in idp_role_set and role_b in idp_role_set
        if sim_obs_times or sim_idp:
            source: Literal["jwt_observation", "idp_roster", "jwt_and_idp_roster"]
            if sim_obs_times and sim_idp:
                source = "jwt_and_idp_roster"
            elif sim_obs_times:
                source = "jwt_observation"
            else:
                source = "idp_roster"
            times = [*sim_obs_times]
            if sim_idp and roster_exported_at is not None:
                times.append(roster_exported_at)
            findings.append(
                AccessReviewSodFinding(
                    subject=subject,
                    issuer=issuer,
                    display_name=display_name,
                    conflict_kind="simultaneous",
                    role_a=role_a,
                    role_b=role_b,
                    source=source,
                    first_detected_at=min(times) if times else None,
                    last_detected_at=max(times) if times else None,
                )
            )
            continue

        obs_a_times = [at for at, roles in observations if role_a in roles]
        obs_b_times = [at for at, roles in observations if role_b in roles]
        a_times = [*obs_a_times]
        b_times = [*obs_b_times]
        if role_a in idp_role_set and roster_exported_at is not None:
            a_times.append(roster_exported_at)
        if role_b in idp_role_set and roster_exported_at is not None:
            b_times.append(roster_exported_at)

        if a_times and b_times:
            obs_involved = bool(obs_a_times or obs_b_times)
            idp_involved = role_a in idp_role_set or role_b in idp_role_set
            if obs_involved and idp_involved:
                chg_source: Literal["jwt_observation", "idp_roster", "jwt_and_idp_roster"] = (
                    "jwt_and_idp_roster"
                )
            elif obs_involved:
                chg_source = "jwt_observation"
            else:
                chg_source = "idp_roster"
            all_times = [*a_times, *b_times]
            findings.append(
                AccessReviewSodFinding(
                    subject=subject,
                    issuer=issuer,
                    display_name=display_name,
                    conflict_kind="in_period_role_change",
                    role_a=role_a,
                    role_b=role_b,
                    source=chg_source,
                    first_detected_at=min(all_times),
                    last_detected_at=max(all_times),
                )
            )

    return findings


def preview_access_review(
    session: Session,
    *,
    from_at: datetime,
    to_at: datetime,
    review_note: str | None = None,
    idp_roster: IdpRoster | None = None,
) -> AccessReviewPreview:
    """Compile a deterministic Access Review preview over ``[from_at, to_at]``."""
    from_utc = _normalize_utc(from_at)
    to_utc = _normalize_utc(to_at)
    db_now = _db_now_utc(session)

    if from_utc > to_utc:
        raise Refused("from_at must not be after to_at")
    if to_utc > db_now:
        raise Refused("to_at must not be in the future")

    clean_note = review_note.strip() if review_note is not None else None
    if clean_note == "":
        clean_note = None

    roster_summary: AccessReviewRosterSummary | None = None
    roster_by_key: dict[tuple[str, str], IdpRosterUser] = {}
    roster_exported_at: datetime | None = None
    if idp_roster is not None:
        parsed_roster = prepare_idp_roster(idp_roster)
        roster = parsed_roster.roster
        roster_exported_at = roster.exported_at
        stale_reasons: list[str] = []
        if roster.exported_at < from_utc or roster.exported_at > to_utc:
            stale_reasons.append("exported_at di luar rentang periode tinjauan")
        if (db_now - roster.exported_at) > timedelta(hours=ROSTER_STALE_HOURS):
            stale_reasons.append(f"exported_at lebih lama dari {ROSTER_STALE_HOURS} jam")
        stale = bool(stale_reasons)
        stale_reason = "; ".join(stale_reasons) if stale_reasons else None
        roster_summary = AccessReviewRosterSummary(
            issuer=roster.issuer,
            exported_at=roster.exported_at,
            roster_sha256=parsed_roster.roster_sha256,
            user_count=len(roster.users),
            stale=stale,
            stale_reason=stale_reason,
        )
        for user in roster.users:
            roster_by_key[(roster.issuer, user.subject)] = user
        if stale:
            reconciliation_posture = (
                f"Daftar IdP dari {roster.issuer} dilampirkan dan direkonsiliasi berdasarkan "
                f"(issuer, subject), dengan peringatan kesegaran ({stale_reason})."
            )
        else:
            reconciliation_posture = (
                f"Daftar IdP dari {roster.issuer} dilampirkan dan direkonsiliasi berdasarkan "
                "(issuer, subject)."
            )
    else:
        reconciliation_posture = (
            "Tidak ada daftar IdP yang dilampirkan; tinjauan disusun dari observasi peran JWT "
            "terverifikasi dan aktivitas audit/tanda tangan dalam periode."
        )

    human_buckets: dict[tuple[str, str], _HumanBucket] = {}
    system_buckets: dict[tuple[str, str], _SystemBucket] = {}

    def _get_human(issuer: str, subject: str, display_name: str) -> _HumanBucket:
        key = (issuer, subject)
        bucket = human_buckets.get(key)
        if bucket is None:
            bucket = _HumanBucket(issuer=issuer, subject=subject, display_name=display_name)
            human_buckets[key] = bucket
        return bucket

    def _get_system(issuer: str, subject: str, display_name: str) -> _SystemBucket:
        key = (issuer, subject)
        bucket = system_buckets.get(key)
        if bucket is None:
            bucket = _SystemBucket(issuer=issuer, subject=subject, display_name=display_name)
            system_buckets[key] = bucket
        return bucket

    obs_table = audit.PRINCIPAL_ROLE_OBSERVATIONS
    obs_rows = (
        session.execute(
            select(obs_table)
            .where(obs_table.c.at >= from_utc, obs_table.c.at <= to_utc)
            .order_by(obs_table.c.at.asc(), obs_table.c.id.asc())
        )
        .mappings()
        .all()
    )
    for row in obs_rows:
        issuer = str(row["issuer"])
        subject = str(row["subject"])
        name = str(row["name"])
        at = _normalize_utc(cast(datetime, row["at"]))
        if issuer in SYSTEM_ISSUERS:
            continue
        raw_roles = row["traceq_roles"] or ()
        canonical_roles, _ = audit.split_roles(str(r) for r in raw_roles)
        bucket = _get_human(issuer, subject, name)
        bucket.touch(at, name)
        bucket.observations.append((at, frozenset(canonical_roles)))
        bucket.latest_obs_roles = canonical_roles
        bucket.observed_roles_union.update(canonical_roles)

    audit_table = audit.AUDIT_TRAIL
    audit_rows = (
        session.execute(
            select(
                audit_table.c.at,
                audit_table.c.subject,
                audit_table.c.issuer,
                audit_table.c.name,
            )
            .where(audit_table.c.at >= from_utc, audit_table.c.at <= to_utc)
            .order_by(audit_table.c.at.asc(), audit_table.c.id.asc())
        )
        .mappings()
        .all()
    )
    for row in audit_rows:
        issuer = str(row["issuer"])
        subject = str(row["subject"])
        name = str(row["name"])
        at = _normalize_utc(cast(datetime, row["at"]))
        if issuer in SYSTEM_ISSUERS:
            _get_system(issuer, subject, name).touch(at, name)
        else:
            bucket = _get_human(issuer, subject, name)
            bucket.touch(at, name)
            bucket.audit_actions += 1

    sig_table = audit.ELECTRONIC_SIGNATURES
    sig_rows = (
        session.execute(
            select(
                sig_table.c.at,
                sig_table.c.signer_subject,
                sig_table.c.signer_issuer,
                sig_table.c.signer_name,
                sig_table.c.is_demo,
            )
            .where(sig_table.c.at >= from_utc, sig_table.c.at <= to_utc)
            .order_by(sig_table.c.at.asc(), sig_table.c.id.asc())
        )
        .mappings()
        .all()
    )
    for row in sig_rows:
        issuer = str(row["signer_issuer"])
        subject = str(row["signer_subject"])
        name = str(row["signer_name"])
        at = _normalize_utc(cast(datetime, row["at"]))
        is_demo = bool(row["is_demo"])
        if issuer in SYSTEM_ISSUERS:
            continue
        bucket = _get_human(issuer, subject, name)
        bucket.touch(at, name)
        if is_demo:
            bucket.signatures_demo += 1
        else:
            bucket.signatures_oidc += 1

    for key, roster_user in roster_by_key.items():
        if key not in human_buckets:
            _get_human(key[0], key[1], roster_user.display_name)

    principals_list: list[AccessReviewPrincipalEntry] = []
    sod_list: list[AccessReviewSodFinding] = []
    dormant_count = 0
    disabled_with_activity_count = 0
    role_mismatch_count = 0
    unmatched_count = 0
    total_audit_actions = 0
    total_sig_oidc = 0
    total_sig_demo = 0

    for key in sorted(human_buckets):
        bucket = human_buckets[key]
        roster_user = roster_by_key.get(key)
        in_idp = roster_user is not None
        idp_roles: tuple[str, ...] | None = (
            audit.split_roles(roster_user.roles)[0] if roster_user is not None else None
        )
        idp_enabled = roster_user.enabled if roster_user is not None else None
        has_activity = (
            bool(bucket.observations)
            or bucket.audit_actions > 0
            or bucket.signatures_oidc > 0
            or bucket.signatures_demo > 0
        )
        dormant = bool(in_idp and idp_enabled is True and not has_activity)
        disabled_with_activity = bool(in_idp and idp_enabled is False and has_activity)
        role_mismatch = bool(
            roster_summary is not None
            and in_idp
            and bool(bucket.observations)
            and idp_roles is not None
            and set(bucket.latest_obs_roles) != set(idp_roles)
        )
        unmatched_in_roster = bool(roster_summary is not None and not in_idp)

        if dormant:
            dormant_count += 1
        if disabled_with_activity:
            disabled_with_activity_count += 1
        if role_mismatch:
            role_mismatch_count += 1
        if unmatched_in_roster:
            unmatched_count += 1

        total_audit_actions += bucket.audit_actions
        total_sig_oidc += bucket.signatures_oidc
        total_sig_demo += bucket.signatures_demo

        principals_list.append(
            AccessReviewPrincipalEntry(
                subject=bucket.subject,
                issuer=bucket.issuer,
                display_name=bucket.display_name,
                observed_roles=tuple(sorted(bucket.observed_roles_union)),
                idp_roles=idp_roles,
                idp_enabled=idp_enabled,
                in_idp_roster=in_idp,
                audit_actions=bucket.audit_actions,
                signatures_oidc=bucket.signatures_oidc,
                signatures_demo=bucket.signatures_demo,
                first_seen=bucket.first_seen,
                last_seen=bucket.last_seen,
                dormant=dormant,
                disabled_with_activity=disabled_with_activity,
                role_mismatch=role_mismatch,
                unmatched_in_roster=unmatched_in_roster,
            )
        )

        sod_list.extend(
            _evaluate_sod(
                issuer=bucket.issuer,
                subject=bucket.subject,
                display_name=bucket.display_name,
                observations=bucket.observations,
                idp_roles=idp_roles,
                roster_exported_at=roster_exported_at,
            )
        )

    system_list: list[AccessReviewSystemActorEntry] = []
    for key in sorted(system_buckets):
        sb = system_buckets[key]
        total_audit_actions += sb.audit_actions
        system_list.append(
            AccessReviewSystemActorEntry(
                subject=sb.subject,
                issuer=sb.issuer,
                display_name=sb.display_name,
                audit_actions=sb.audit_actions,
                first_seen=sb.first_seen,
                last_seen=sb.last_seen,
            )
        )

    sod_sorted = tuple(
        sorted(
            sod_list,
            key=lambda f: (f.issuer, f.subject, f.conflict_kind, f.role_a, f.role_b),
        )
    )
    sim_count = sum(1 for f in sod_sorted if f.conflict_kind == "simultaneous")
    chg_count = sum(1 for f in sod_sorted if f.conflict_kind == "in_period_role_change")

    counts = AccessReviewCounts(
        human_principals=len(principals_list),
        system_actors=len(system_list),
        simultaneous_sod_conflicts=sim_count,
        role_change_sod_conflicts=chg_count,
        dormant_principals=dormant_count,
        disabled_with_activity=disabled_with_activity_count,
        role_mismatches=role_mismatch_count,
        unmatched_in_roster=unmatched_count,
        total_audit_actions=total_audit_actions,
        total_signatures_oidc=total_sig_oidc,
        total_signatures_demo=total_sig_demo,
    )

    principals = tuple(principals_list)
    system_actors = tuple(system_list)

    raw_payload: dict[str, Any] = {
        "from_at": from_utc.isoformat(),
        "to_at": to_utc.isoformat(),
        "review_note": clean_note,
        "reconciliation_posture": reconciliation_posture,
        "roster": None if roster_summary is None else roster_summary.model_dump(mode="json"),
        "counts": counts.model_dump(mode="json"),
        "principals": [p.model_dump(mode="json") for p in principals],
        "sod_findings": [f.model_dump(mode="json") for f in sod_sorted],
        "system_actors": [a.model_dump(mode="json") for a in system_actors],
    }
    substance_payload = typesettable_payload(raw_payload)
    content_hash = digest(substance_payload)

    return AccessReviewPreview(
        from_at=from_utc,
        to_at=to_utc,
        review_note=clean_note,
        reconciliation_posture=reconciliation_posture,
        roster=roster_summary,
        counts=counts,
        principals=principals,
        sod_findings=sod_sorted,
        system_actors=system_actors,
        content_hash=content_hash,
        substance_payload=substance_payload,
    )


def _export_of(m: RowMapping) -> AccessReviewExport:
    stored = parse_access_review_snapshot(m["snapshot_json"], str(m["template_version"]))
    sig = stored.electronic_signature
    return AccessReviewExport(
        id=int(m["id"]),
        at=m["at"],
        actor=audit.actor_of_row(m),
        from_at=stored.from_at,
        to_at=stored.to_at,
        review_note=stored.review_note,
        reconciliation_posture=stored.reconciliation_posture,
        roster=stored.roster,
        counts=stored.counts,
        principals=stored.principals,
        sod_findings=stored.sod_findings,
        system_actors=stored.system_actors,
        snapshot_hash=str(m["snapshot_hash"]),
        pdf_sha256=str(m["pdf_sha256"]),
        template_version=str(m["template_version"]),
        typst_version=str(m["typst_version"]),
        recomputed_snapshot_hash=access_review_snapshot_hash(stored),
        claimed_content_hash=None if sig is None else sig.content_hash,
        approval_note=stored.approval_note,
    )


def signature_verified(
    export: AccessReviewExport, sig: audit.ElectronicSignature | None
) -> bool | None:
    """Verify the stored signature ``content_hash`` and snapshot integrity."""
    if sig is None or sig.content_payload is None:
        return None
    return (
        audit.verify_signature(sig, digest(sig.content_payload))
        and export.recomputed_snapshot_hash == export.snapshot_hash
        and export.claimed_content_hash == sig.content_hash
    )


def issue_access_review(
    session: Session,
    actor: audit.Actor,
    *,
    from_at: datetime,
    to_at: datetime,
    expected_content_hash: str,
    review_note: str | None = None,
    idp_roster: IdpRoster | None = None,
    auth_time: datetime | None,
    jti: str | None,
    is_demo: bool = False,
) -> AccessReviewExport:
    """Sign and persist an immutable Access Review export + Typst PDF snapshot."""
    auth_time, jti = audit.require_signing_claims(auth_time, jti)
    preview = preview_access_review(
        session,
        from_at=from_at,
        to_at=to_at,
        review_note=review_note,
        idp_roster=idp_roster,
    )
    if preview.content_hash != expected_content_hash:
        raise Conflict(
            "Access Review content_hash mismatch: preview changed since review; reload and retry"
        )

    db_now_raw: Any = session.execute(select(text("date_trunc('second', now())"))).scalar_one()
    db_now = _normalize_utc(cast(datetime, db_now_raw))

    approval_note = audit.DEMO_SIGNATURE_LABEL if is_demo else audit.ELECTRONIC_SIGNATURE_LABEL
    sig_claim = AccessReviewSignatureClaim(
        record_type="access_review",
        signature_meaning="reviewed",
        content_hash=preview.content_hash,
        hash_scheme_version=1,
        signer_subject=actor.subject,
        signer_issuer=actor.issuer,
        signer_name=actor.name,
        auth_time=auth_time,
        signed_at=db_now,
        is_demo=is_demo,
        label=approval_note,
    )
    snapshot = typesettable_access_review_snapshot(
        AccessReviewSnapshot(
            generated_at=db_now,
            from_at=preview.from_at,
            to_at=preview.to_at,
            reviewer_name=actor.name,
            reviewer_subject=actor.subject,
            reviewer_issuer=actor.issuer,
            review_note=preview.review_note,
            approval_note=approval_note,
            reconciliation_posture=preview.reconciliation_posture,
            roster=preview.roster,
            counts=preview.counts,
            principals=preview.principals,
            sod_findings=preview.sod_findings,
            system_actors=preview.system_actors,
            electronic_signature=sig_claim,
        )
    )
    pdf_bytes = render_access_review_pdf(
        snapshot,
        template_version=ACCESS_REVIEW_TEMPLATE_VERSION,
    )
    snap_hash = access_review_snapshot_hash(snapshot)
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()

    inserted = (
        session.execute(
            insert(REPORT_EXPORTS)
            .values(
                round_id=None,
                execution_id=None,
                report_kind="access_review",
                subject=actor.subject,
                issuer=actor.issuer,
                name=actor.name,
                snapshot_json=snapshot.model_dump(mode="json"),
                snapshot_hash=snap_hash,
                pdf_sha256=pdf_sha,
                template_version=ACCESS_REVIEW_TEMPLATE_VERSION,
                typst_version=TYPST_VERSION,
            )
            .returning(*REPORT_EXPORTS.c)
        )
        .mappings()
        .one()
    )
    export = _export_of(inserted)
    sig = audit.record_signature(
        session,
        actor,
        record_type="access_review",
        signature_meaning="reviewed",
        content_hash=preview.content_hash,
        auth_time=auth_time,
        jti=jti,
        is_demo=is_demo,
        report_export_id=export.id,
        content_payload=preview.substance_payload,
    )
    new_audit: dict[str, audit.JsonValue] = {
        "export_id": export.id,
        "report_kind": "access_review",
        "from_at": preview.from_at.isoformat(),
        "to_at": preview.to_at.isoformat(),
        "roster_sha256": None if preview.roster is None else preview.roster.roster_sha256,
        "snapshot_hash": snap_hash,
        "pdf_sha256": pdf_sha,
        "template_version": ACCESS_REVIEW_TEMPLATE_VERSION,
        "typst_version": TYPST_VERSION,
        **audit.signature_audit_fields(sig),
    }
    audit.append(
        session,
        actor,
        "access review signed",
        "access_review",
        str(export.id),
        new=new_audit,
    )
    return export


def list_access_reviews(
    session: Session,
    *,
    limit: int = 50,
    before_id: int | None = None,
) -> tuple[list[AccessReviewExport], bool]:
    """List immutable Access Review exports, newest first."""
    stmt = select(REPORT_EXPORTS).where(REPORT_EXPORTS.c.report_kind == "access_review")
    if before_id is not None:
        stmt = stmt.where(REPORT_EXPORTS.c.id < before_id)
    stmt = stmt.order_by(REPORT_EXPORTS.c.id.desc()).limit(limit + 1)
    rows = [_export_of(m) for m in session.execute(stmt).mappings()]
    has_more = len(rows) > limit
    return rows[:limit], has_more


def render_stored_access_review_pdf(session: Session, export_id: int) -> bytes:
    """Re-render a stored Access Review PDF from ``snapshot_json`` and verify SHA-256."""
    row = (
        session.execute(
            select(
                REPORT_EXPORTS.c.snapshot_json,
                REPORT_EXPORTS.c.pdf_sha256,
                REPORT_EXPORTS.c.template_version,
                REPORT_EXPORTS.c.typst_version,
            ).where(
                REPORT_EXPORTS.c.id == export_id,
                REPORT_EXPORTS.c.report_kind == "access_review",
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        raise NotFound(f"no access review export {export_id}")
    template_version = str(row["template_version"])
    check_template_supported(template_version, ACCESS_REVIEW_TEMPLATE_VERSIONS)
    snapshot = parse_access_review_snapshot(row["snapshot_json"], template_version)
    pdf_bytes = render_access_review_pdf(snapshot, template_version=template_version)
    check_rendered_pdf(
        pdf_bytes,
        str(row["pdf_sha256"]),
        stored_typst_version=str(row["typst_version"]),
    )
    return pdf_bytes
