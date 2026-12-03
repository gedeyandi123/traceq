"""Fast unit tests for Access Review IdP roster parser, Typst PDF, auth hook & cache (#547)."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from traceq.access_review.api import _MAX_REQUEST_BODY_BYTES, create_router
from traceq.access_review.roster import (
    ROSTER_MAX_BYTES,
    ROSTER_MAX_ROLES_PER_USER,
    ROSTER_MAX_USERS,
    RosterInvalid,
    RosterTooLarge,
    parse_idp_roster_json,
)
from traceq.audit.api import AuditIntegrityView, _IntegrityVerifierCache
from traceq.identity import (
    APPROVING_ROLE,
    DECIDING_ROLE,
    IdentitySettings,
    Principal,
    Verifier,
    authenticate,
)
from traceq.identity.tokens import InvalidToken
from traceq.reports import (
    ACCESS_REVIEW_TEMPLATE_VERSION,
    AccessReviewCounts,
    AccessReviewPrincipalEntry,
    AccessReviewRosterSummary,
    AccessReviewSignatureClaim,
    AccessReviewSnapshot,
    AccessReviewSodFinding,
    AccessReviewSystemActorEntry,
    ReportNotReproducible,
    access_review_snapshot_hash,
    check_rendered_pdf,
    render_access_review_pdf,
    typesettable_access_review_snapshot,
)


def _valid_roster_dict(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema_version": 1,
        "issuer": "https://idp.example.local/realms/traceq",
        "exported_at": "2026-12-03T08:00:00Z",
        "users": [
            {
                "subject": "u-1",
                "display_name": "Ayu Pratama",
                "enabled": True,
                "roles": [DECIDING_ROLE],
            },
            {
                "subject": "u-2",
                "display_name": "Dewi Lestari",
                "enabled": False,
                "roles": [APPROVING_ROLE, "default-roles-traceq"],
            },
        ],
    }
    base.update(overrides)
    return base


def test_roster_parser_valid_and_deterministic_sha256() -> None:
    raw_a = json.dumps(_valid_roster_dict(), indent=2)
    raw_b = json.dumps(_valid_roster_dict(), sort_keys=True, separators=(",", ":"))
    parsed_a = parse_idp_roster_json(raw_a)
    parsed_b = parse_idp_roster_json(raw_b.encode("utf-8"))
    assert parsed_a.roster_sha256 == parsed_b.roster_sha256
    assert len(parsed_a.roster_sha256) == 64
    assert parsed_a.roster.schema_version == 1
    assert len(parsed_a.roster.users) == 2


def test_roster_parser_rejects_extra_fields_credentials_and_caps() -> None:
    # Raw realm export containing credentials or unknown top-level / user keys.
    with_creds = _valid_roster_dict(credentials=[{"type": "password", "value": "secret"}])
    with pytest.raises(RosterInvalid):
        parse_idp_roster_json(json.dumps(with_creds))

    with_user_extra = _valid_roster_dict(
        users=[
            {
                "subject": "u-1",
                "display_name": "Ayu",
                "enabled": True,
                "roles": [DECIDING_ROLE],
                "credentials": [],
            }
        ]
    )
    with pytest.raises(RosterInvalid):
        parse_idp_roster_json(json.dumps(with_user_extra))

    # > 512 KB raw byte cap.
    oversized = b" " * (ROSTER_MAX_BYTES + 1)
    with pytest.raises(RosterTooLarge):
        parse_idp_roster_json(oversized)

    # > 5,000 users cap.
    too_many_users = _valid_roster_dict(
        users=[
            {
                "subject": f"u-{i}",
                "display_name": f"User {i}",
                "enabled": True,
                "roles": [],
            }
            for i in range(ROSTER_MAX_USERS + 1)
        ]
    )
    with pytest.raises(RosterInvalid):
        parse_idp_roster_json(json.dumps(too_many_users))

    # > 64 roles/user cap.
    too_many_roles = _valid_roster_dict(
        users=[
            {
                "subject": "u-1",
                "display_name": "Ayu",
                "enabled": True,
                "roles": [f"role-{i}" for i in range(ROSTER_MAX_ROLES_PER_USER + 1)],
            }
        ]
    )
    with pytest.raises(RosterInvalid):
        parse_idp_roster_json(json.dumps(too_many_roles))

    # > 200 characters string cap.
    too_long_name = _valid_roster_dict(
        users=[
            {
                "subject": "u-1",
                "display_name": "A" * 201,
                "enabled": True,
                "roles": [],
            }
        ]
    )
    with pytest.raises(RosterInvalid):
        parse_idp_roster_json(json.dumps(too_long_name))

    # Duplicate subjects, naive exported_at, and non-boolean enabled.
    dup_subjects = _valid_roster_dict(
        users=[
            {"subject": "u-1", "display_name": "A", "enabled": True, "roles": []},
            {"subject": "u-1", "display_name": "B", "enabled": True, "roles": []},
        ]
    )
    with pytest.raises(RosterInvalid):
        parse_idp_roster_json(json.dumps(dup_subjects))

    naive_dt = _valid_roster_dict(exported_at="2026-12-03T08:00:00")
    with pytest.raises(RosterInvalid):
        parse_idp_roster_json(json.dumps(naive_dt))

    non_bool = _valid_roster_dict(
        users=[{"subject": "u-1", "display_name": "A", "enabled": "true", "roles": []}]
    )
    with pytest.raises(RosterInvalid):
        parse_idp_roster_json(json.dumps(non_bool))


def test_access_review_pdf_deterministic_and_honest_language() -> None:
    now = datetime(2026, 12, 3, 10, 0, 0, tzinfo=UTC)
    snap = typesettable_access_review_snapshot(
        AccessReviewSnapshot(
            generated_at=now,
            from_at=now - timedelta(days=30),
            to_at=now,
            reviewer_name="Dewi\u200b Anggraini",
            reviewer_subject="dewi",
            reviewer_issuer="https://idp.example.local",
            review_note="Tinjauan kuartalan\u202e selesai",
            approval_note="Electronic Signature — designed for 21 CFR Part 11, not validated",
            reconciliation_posture="Daftar IdP dilampirkan dan direkonsiliasi.",
            roster=AccessReviewRosterSummary(
                issuer="https://idp.example.local",
                exported_at=now - timedelta(hours=2),
                roster_sha256="a" * 64,
                user_count=2,
                stale=False,
            ),
            counts=AccessReviewCounts(
                human_principals=1,
                system_actors=1,
                simultaneous_sod_conflicts=1,
                role_change_sod_conflicts=0,
                dormant_principals=0,
                disabled_with_activity=0,
                role_mismatches=0,
                unmatched_in_roster=0,
                total_audit_actions=4,
                total_signatures_oidc=1,
                total_signatures_demo=0,
            ),
            principals=(
                AccessReviewPrincipalEntry(
                    subject="u-1",
                    issuer="https://idp.example.local",
                    display_name="Ayu",
                    observed_roles=(DECIDING_ROLE, APPROVING_ROLE),
                    idp_roles=(DECIDING_ROLE, APPROVING_ROLE),
                    idp_enabled=True,
                    in_idp_roster=True,
                    audit_actions=3,
                    signatures_oidc=1,
                    signatures_demo=0,
                    first_seen=now - timedelta(days=5),
                    last_seen=now - timedelta(days=1),
                ),
            ),
            sod_findings=(
                AccessReviewSodFinding(
                    subject="u-1",
                    issuer="https://idp.example.local",
                    display_name="Ayu",
                    conflict_kind="simultaneous",
                    role_a=DECIDING_ROLE,
                    role_b=APPROVING_ROLE,
                    source="jwt_and_idp_roster",
                    first_detected_at=now - timedelta(days=1),
                    last_detected_at=now - timedelta(days=1),
                ),
            ),
            system_actors=(
                AccessReviewSystemActorEntry(
                    subject="system:upload-worker",
                    issuer="traceq",
                    display_name="traceq upload worker",
                    audit_actions=1,
                    first_seen=now - timedelta(days=2),
                    last_seen=now - timedelta(days=2),
                ),
            ),
            electronic_signature=AccessReviewSignatureClaim(
                record_type="access_review",
                signature_meaning="reviewed",
                content_hash="b" * 64,
                hash_scheme_version=1,
                signer_subject="dewi",
                signer_issuer="https://idp.example.local",
                signer_name="Dewi Anggraini",
                auth_time=now - timedelta(seconds=10),
                signed_at=now,
                is_demo=False,
                label="Electronic Signature — designed for 21 CFR Part 11, not validated",
            ),
        )
    )
    assert "\u200b" not in snap.reviewer_name
    assert "\u202e" not in (snap.review_note or "")
    assert "compliant" not in json.dumps(snap.model_dump(mode="json")).lower()

    typ_source = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "traceq"
        / "reports"
        / "access_review_report_v1.typ"
    ).read_text(encoding="utf-8")
    assert "compliant" not in typ_source.lower()

    pdf1 = render_access_review_pdf(snap, template_version=ACCESS_REVIEW_TEMPLATE_VERSION)
    pdf2 = render_access_review_pdf(snap, template_version=ACCESS_REVIEW_TEMPLATE_VERSION)
    assert pdf1.startswith(b"%PDF-")
    assert pdf1 == pdf2
    assert access_review_snapshot_hash(snap) == access_review_snapshot_hash(snap)

    import hashlib

    sha = hashlib.sha256(pdf1).hexdigest()
    check_rendered_pdf(pdf1, sha, stored_typst_version="0.15.2")
    with pytest.raises(ReportNotReproducible):
        check_rendered_pdf(pdf1, "0" * 64, stored_typst_version="0.15.2")


def test_authenticate_on_verified_hook_and_fail_open(caplog: pytest.LogCaptureFixture) -> None:
    observed: list[Principal] = []
    expected = Principal(
        subject="sub-1",
        issuer="https://idp.local",
        name="Ayu",
        roles=frozenset({DECIDING_ROLE}),
    )

    class _StubVerifier(Verifier):
        def __init__(self) -> None:
            super().__init__(IdentitySettings(issuer="https://idp.local", audience="traceq"))

        def verify(self, token: str) -> Principal:
            if token == "good":
                return expected
            raise InvalidToken("bad")

    verifier = _StubVerifier()
    dep = authenticate(verifier, on_verified=observed.append)
    app = FastAPI()

    @app.get("/ping", dependencies=[Depends(dep)])
    def _ping() -> dict[str, bool]:
        return {"ok": True}

    client = TestClient(app)
    assert client.get("/ping").status_code == 401
    assert client.get("/ping", headers={"Authorization": "Bearer bad"}).status_code == 401
    assert observed == []

    res = client.get("/ping", headers={"Authorization": "Bearer good"})
    assert res.status_code == 200
    assert observed == [expected]

    # Hook failure fails open with structured warning log.
    def _boom(_who: Principal) -> None:
        raise RuntimeError("transient db blip")

    dep_fail_open = authenticate(verifier, on_verified=_boom)
    app_fail_open = FastAPI()

    @app_fail_open.get("/ping", dependencies=[Depends(dep_fail_open)])
    def _ping2() -> dict[str, bool]:
        return {"ok": True}

    with caplog.at_level(logging.WARNING, logger="traceq.identity.http"):
        res2 = TestClient(app_fail_open).get("/ping", headers={"Authorization": "Bearer good"})
    assert res2.status_code == 200
    assert "principal verification hook failed" in caplog.text


def test_integrity_verifier_cache_single_flight_and_no_error_caching() -> None:
    cache = _IntegrityVerifierCache(ttl_seconds=10.0)
    calls = 0
    barrier = threading.Barrier(2)

    def _compute() -> AuditIntegrityView:
        nonlocal calls
        calls += 1
        time.sleep(0.05)
        return AuditIntegrityView(
            in_db_chain_valid=True,
            checked_rows=10,
            head_chain_seq=10,
            head_entry_hash="a" * 64,
            first_broken_seq=None,
            off_db_anchor_checked=False,
        )

    results: list[AuditIntegrityView] = []
    errors: list[BaseException] = []

    def _worker() -> None:
        try:
            barrier.wait(timeout=2)
            results.append(cache.get_or_compute(_compute))
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert not errors
    assert len(results) == 2
    assert calls == 1

    # Failures are not cached.
    err_cache = _IntegrityVerifierCache(ttl_seconds=10.0)
    attempt = 0

    def _flaky() -> AuditIntegrityView:
        nonlocal attempt
        attempt += 1
        if attempt == 1:
            raise RuntimeError("timeout")
        return AuditIntegrityView(
            in_db_chain_valid=True,
            checked_rows=1,
            head_chain_seq=1,
            head_entry_hash="b" * 64,
            first_broken_seq=None,
            off_db_anchor_checked=False,
        )

    with pytest.raises(RuntimeError, match="timeout"):
        err_cache.get_or_compute(_flaky)
    ok = err_cache.get_or_compute(_flaky)
    assert ok.checked_rows == 1
    assert attempt == 2


def test_bounded_json_route_rejects_chunked_oversized_body_without_content_length() -> None:
    """Chunked POST without Content-Length fails with 413 during streaming receive."""
    from fastapi import Request

    def _fake_principal(request: Request) -> Principal:
        _ = request
        return Principal(
            subject="s",
            issuer="i",
            name="Tester",
            roles=frozenset({APPROVING_ROLE}),
        )

    app = FastAPI()
    app.include_router(
        create_router(None, _fake_principal, fresh_auth=lambda p: p),
    )
    client = TestClient(app)

    def _chunked_body():
        chunk = b"x" * 65_536
        for _ in range((_MAX_REQUEST_BODY_BYTES // len(chunk)) + 2):
            yield chunk

    res = client.post(
        "/audit/access-reviews/preview",
        content=_chunked_body(),
        headers={"content-type": "application/json"},
    )
    assert res.status_code == 413
    assert "512 KB" in res.text
