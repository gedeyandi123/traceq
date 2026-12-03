"""Fast unit tests for audit_trail canonical hashing, role splitting, and signature anchoring."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from traceq.audit.chain import (
    GENESIS_PREV_HASH,
    HASH_SCHEME_VERSION_V1,
    build_canonical_payload,
    compute_entry_hash,
    format_utc_timestamp,
)
from traceq.audit.observations import TRACEQ_ROLES, split_roles
from traceq.audit.signatures import ElectronicSignature, signature_audit_fields
from traceq.identity import (
    APPROVING_ROLE,
    DECIDING_ROLE,
    EXECUTING_ROLE,
    WITNESSING_ROLE,
)


def test_traceq_roles_match_identity_constants() -> None:
    assert (
        frozenset({DECIDING_ROLE, APPROVING_ROLE, EXECUTING_ROLE, WITNESSING_ROLE}) == TRACEQ_ROLES
    )


def test_format_utc_timestamp_normalizes_offset_and_rejects_naive() -> None:
    assert format_utc_timestamp(None) is None
    jakarta = timezone(timedelta(hours=7))
    dt = datetime(2026, 12, 3, 10, 15, 30, 4200, tzinfo=jakarta)
    assert format_utc_timestamp(dt) == "2026-12-03T03:15:30.004200Z"

    with pytest.raises(ValueError, match="timezone-aware"):
        format_utc_timestamp(datetime(2026, 12, 3, 10, 15, 30))


def test_build_canonical_payload_frames_null_empty_and_multibyte_utf8() -> None:
    at_utc = datetime(2026, 12, 3, 3, 15, 30, 123456, tzinfo=UTC)
    at_wib = at_utc.astimezone(timezone(timedelta(hours=7)))

    payload_utc = build_canonical_payload(
        hash_scheme_version=HASH_SCHEME_VERSION_V1,
        chain_seq=1,
        prev_hash=GENESIS_PREV_HASH,
        entry_id=42,
        at=at_utc,
        subject="sub-1",
        issuer="https://idp.example",
        name="Budi – QA",
        action="decision recorded",
        record_type="proposal",
        record_id="p-42",
        old_value_text=None,
        new_value_text='{"z": 1, "aa": 2, "amt": 1.50}',
        reason="",
    )
    payload_wib = build_canonical_payload(
        hash_scheme_version=HASH_SCHEME_VERSION_V1,
        chain_seq=1,
        prev_hash=GENESIS_PREV_HASH,
        entry_id=42,
        at=at_wib,
        subject="sub-1",
        issuer="https://idp.example",
        name="Budi – QA",
        action="decision recorded",
        record_type="proposal",
        record_id="p-42",
        old_value_text=None,
        new_value_text='{"z": 1, "aa": 2, "amt": 1.50}',
        reason="",
    )
    assert payload_utc == payload_wib
    assert payload_utc.startswith("v1|S1:1|S1:1|S64:" + GENESIS_PREV_HASH + "|")
    # En-dash '–' is 3 bytes in UTF-8, so "Budi – QA" is 11 octets, not 9 characters.
    assert "|S11:Budi – QA|" in payload_utc
    # SQL NULL is framed as N|, empty string as S0:|.
    assert "|N|S30:" in payload_utc
    assert payload_utc.endswith("|S0:|")

    digest = compute_entry_hash(
        hash_scheme_version=HASH_SCHEME_VERSION_V1,
        chain_seq=1,
        prev_hash=GENESIS_PREV_HASH,
        entry_id=42,
        at=at_utc,
        subject="sub-1",
        issuer="https://idp.example",
        name="Budi – QA",
        action="decision recorded",
        record_type="proposal",
        record_id="p-42",
        old_value_text=None,
        new_value_text='{"z": 1, "aa": 2, "amt": 1.50}',
        reason="",
    )
    assert len(digest) == 64


def test_build_canonical_payload_rejects_unsupported_version() -> None:
    with pytest.raises(ValueError, match="unsupported"):
        build_canonical_payload(
            hash_scheme_version=2,
            chain_seq=1,
            prev_hash=GENESIS_PREV_HASH,
            entry_id=1,
            at=datetime.now(UTC),
            subject="s",
            issuer="i",
            name="n",
            action="a",
            record_type="t",
            record_id="r",
            old_value_text=None,
            new_value_text=None,
            reason=None,
        )


def test_split_roles_separates_traceq_and_other_roles() -> None:
    traceq_roles, other_count = split_roles(
        [
            "default-roles-traceq",
            "qualification-witness",
            "offline_access",
            "qualification-decider",
            "qualification-decider",
            "uma_authorization",
        ]
    )
    assert traceq_roles == ("qualification-decider", "qualification-witness")
    assert other_count == 3


def test_signature_audit_fields_extracts_all_five_anchoring_keys() -> None:
    jakarta = timezone(timedelta(hours=7))
    sig = ElectronicSignature(
        id=99,
        at=datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC),
        protocol_event_id=7,
        deviation_event_id=None,
        witness_confirmation_id=None,
        report_export_id=None,
        record_type="protocol_approval",
        signature_meaning="approved",
        content_hash="a" * 64,
        hash_scheme_version=1,
        content_payload=None,
        signer_subject="sub-dewi",
        signer_issuer="https://idp.example",
        signer_name="Dewi",
        auth_time=datetime(2026, 12, 3, 17, 0, 0, tzinfo=jakarta),
        jti="jti-123",
        is_demo=False,
    )
    assert signature_audit_fields(sig) == {
        "signature_id": 99,
        "signature_content_hash": "a" * 64,
        "signature_meaning": "approved",
        "auth_time": "2026-12-03T10:00:00+00:00",
        "is_demo": False,
    }
