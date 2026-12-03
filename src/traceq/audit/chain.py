"""Independent Python verifier for the Postgres-enforced audit_trail hash chain (ADR 0007)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

GENESIS_PREV_HASH = "0" * 64
HASH_SCHEME_VERSION_V1 = 1


@dataclass(frozen=True)
class ChainVerificationResult:
    """Outcome of verifying ``public.audit_trail`` from genesis to head."""

    valid: bool
    checked_rows: int
    head_chain_seq: int
    head_entry_id: int | None
    head_entry_at: datetime | None
    head_entry_hash: str
    first_broken_seq: int | None
    failure_reason: str | None


def format_utc_timestamp(dt: datetime | None) -> str | None:
    """Format a timezone-aware datetime as UTC ISO-8601 with microsecond precision."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        raise ValueError("audit_trail timestamp must be timezone-aware")
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _frame_field(value: str | None) -> str:
    if value is None:
        return "N|"
    octet_len = len(value.encode("utf-8"))
    return f"S{octet_len}:{value}|"


def build_canonical_payload(
    *,
    hash_scheme_version: int,
    chain_seq: int,
    prev_hash: str,
    entry_id: int,
    at: datetime,
    subject: str,
    issuer: str,
    name: str,
    action: str,
    record_type: str,
    record_id: str,
    old_value_text: str | None,
    new_value_text: str | None,
    reason: str | None,
) -> str:
    """Build the canonical ``v1`` payload matching ``public.compute_audit_trail_entry_hash``."""
    if hash_scheme_version != HASH_SCHEME_VERSION_V1:
        raise ValueError(f"unsupported audit_trail hash_scheme_version: {hash_scheme_version}")
    at_utc = format_utc_timestamp(at)
    fields: tuple[str | None, ...] = (
        str(hash_scheme_version),
        str(chain_seq),
        prev_hash,
        str(entry_id),
        at_utc,
        subject,
        issuer,
        name,
        action,
        record_type,
        record_id,
        old_value_text,
        new_value_text,
        reason,
    )
    return "v1|" + "".join(_frame_field(field) for field in fields)


def compute_entry_hash(
    *,
    hash_scheme_version: int,
    chain_seq: int,
    prev_hash: str,
    entry_id: int,
    at: datetime,
    subject: str,
    issuer: str,
    name: str,
    action: str,
    record_type: str,
    record_id: str,
    old_value_text: str | None,
    new_value_text: str | None,
    reason: str | None,
) -> str:
    """Compute the SHA-256 hex digest for an ``audit_trail`` row."""
    payload = build_canonical_payload(
        hash_scheme_version=hash_scheme_version,
        chain_seq=chain_seq,
        prev_hash=prev_hash,
        entry_id=entry_id,
        at=at,
        subject=subject,
        issuer=issuer,
        name=name,
        action=action,
        record_type=record_type,
        record_id=record_id,
        old_value_text=old_value_text,
        new_value_text=new_value_text,
        reason=reason,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


_VERIFY_BATCH_SQL = text(
    """
    SELECT
        id,
        at,
        subject,
        issuer,
        name,
        action,
        record_type,
        record_id,
        old_value::text AS old_value_text,
        new_value::text AS new_value_text,
        reason,
        chain_seq,
        prev_hash,
        entry_hash,
        hash_scheme_version
    FROM public.audit_trail
    WHERE chain_seq > :last_seq
    ORDER BY chain_seq ASC
    LIMIT :batch_size
    """
)


def verify_chain(
    session: Session,
    *,
    batch_size: int = 1000,
    statement_timeout_ms: int | None = None,
) -> ChainVerificationResult:
    """Verify ``public.audit_trail`` in a ``REPEATABLE READ READ ONLY`` transaction.

    Must be called at the start of the session's transaction before any query runs. Reads
    ``old_value::text`` and ``new_value::text`` as raw SQL text (never deserialized JSONB).
    """
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    if statement_timeout_ms is not None and statement_timeout_ms <= 0:
        raise ValueError("statement_timeout_ms must be positive")

    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
    if statement_timeout_ms is not None:
        session.execute(
            text("SELECT pg_catalog.set_config('statement_timeout', :timeout, true)"),
            {"timeout": str(statement_timeout_ms)},
        )

    expected_seq = 1
    expected_prev_hash = GENESIS_PREV_HASH
    checked_rows = 0
    head_chain_seq = 0
    head_entry_id: int | None = None
    head_entry_at: datetime | None = None
    head_entry_hash = GENESIS_PREV_HASH

    last_seq = 0
    while True:
        rows = (
            session.execute(
                _VERIFY_BATCH_SQL,
                {"last_seq": last_seq, "batch_size": batch_size},
            )
            .mappings()
            .all()
        )
        if not rows:
            break

        for row in rows:
            row_seq = int(row["chain_seq"])
            if row_seq != expected_seq:
                return ChainVerificationResult(
                    valid=False,
                    checked_rows=checked_rows,
                    head_chain_seq=head_chain_seq,
                    head_entry_id=head_entry_id,
                    head_entry_at=head_entry_at,
                    head_entry_hash=head_entry_hash,
                    first_broken_seq=expected_seq,
                    failure_reason=f"chain_seq gap: expected {expected_seq}, got {row_seq}",
                )

            row_prev_hash = str(row["prev_hash"])
            if row_prev_hash != expected_prev_hash:
                return ChainVerificationResult(
                    valid=False,
                    checked_rows=checked_rows,
                    head_chain_seq=head_chain_seq,
                    head_entry_id=head_entry_id,
                    head_entry_at=head_entry_at,
                    head_entry_hash=head_entry_hash,
                    first_broken_seq=row_seq,
                    failure_reason=f"prev_hash mismatch at chain_seq {row_seq}",
                )

            scheme = int(row["hash_scheme_version"])
            if scheme != HASH_SCHEME_VERSION_V1:
                return ChainVerificationResult(
                    valid=False,
                    checked_rows=checked_rows,
                    head_chain_seq=head_chain_seq,
                    head_entry_id=head_entry_id,
                    head_entry_at=head_entry_at,
                    head_entry_hash=head_entry_hash,
                    first_broken_seq=row_seq,
                    failure_reason=(
                        f"unsupported hash_scheme_version {scheme} at chain_seq {row_seq}"
                    ),
                )

            row_entry_id = int(row["id"])
            row_at: datetime = row["at"]
            row_entry_hash = str(row["entry_hash"])
            computed = compute_entry_hash(
                hash_scheme_version=scheme,
                chain_seq=row_seq,
                prev_hash=row_prev_hash,
                entry_id=row_entry_id,
                at=row_at,
                subject=str(row["subject"]),
                issuer=str(row["issuer"]),
                name=str(row["name"]),
                action=str(row["action"]),
                record_type=str(row["record_type"]),
                record_id=str(row["record_id"]),
                old_value_text=row["old_value_text"],
                new_value_text=row["new_value_text"],
                reason=row["reason"],
            )
            if computed != row_entry_hash:
                return ChainVerificationResult(
                    valid=False,
                    checked_rows=checked_rows,
                    head_chain_seq=head_chain_seq,
                    head_entry_id=head_entry_id,
                    head_entry_at=head_entry_at,
                    head_entry_hash=head_entry_hash,
                    first_broken_seq=row_seq,
                    failure_reason=f"entry_hash mismatch at chain_seq {row_seq}",
                )

            checked_rows += 1
            head_chain_seq = row_seq
            head_entry_id = row_entry_id
            head_entry_at = row_at
            head_entry_hash = row_entry_hash
            expected_seq = row_seq + 1
            expected_prev_hash = row_entry_hash
            last_seq = row_seq

        if len(rows) < batch_size:
            break

    return ChainVerificationResult(
        valid=True,
        checked_rows=checked_rows,
        head_chain_seq=head_chain_seq,
        head_entry_id=head_entry_id,
        head_entry_at=head_entry_at,
        head_entry_hash=head_entry_hash,
        first_broken_seq=None,
        failure_reason=None,
    )
