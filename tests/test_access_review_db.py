"""DB & API integration tests for Access Review, migration 0031, and JWT observation (#547)."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
import jwt
import pytest
from alembic import command
from alembic.config import Config
from conftest import ADMIN_URL, Databases, DemoIssuer
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import URL, Connection, make_url, text
from sqlalchemy.exc import IntegrityError
from test_proposals_api import add_run, bearer, configured, token
from test_protocol_approval_api import persona_token

from traceq.access_review import SOD_CONFLICT_PAIRS
from traceq.access_review.api import create_router as access_review_router
from traceq.audit import Actor, append, record_role_observation
from traceq.db import OWNER_ROLE, engine, transaction
from traceq.db.database import HERE as DB_HERE
from traceq.identity import (
    APPROVING_ROLE,
    DECIDING_ROLE,
    EXECUTING_ROLE,
    WITNESSING_ROLE,
    IdentitySettings,
    Verifier,
    authenticate,
)
from traceq.identity.issuer import PERSONAS
from traceq.reports import check_rendered_pdf

pytestmark = pytest.mark.db


def _alembic_config(owner_url: URL) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(DB_HERE / "migrations"))
    cfg.attributes["url"] = owner_url
    return cfg


def _temp_db(postgres_admin: Connection, target_rev: str) -> tuple[str, URL]:
    name = f"traceq_0031_{uuid4().hex[:12]}"
    postgres_admin.execute(text(f'CREATE DATABASE "{name}" OWNER {OWNER_ROLE}'))
    owner_url = make_url(ADMIN_URL).set(database=name, username=OWNER_ROLE, password=OWNER_ROLE)
    command.upgrade(_alembic_config(owner_url), target_rev)
    return name, owner_url


def _custom_token(
    issuer: DemoIssuer,
    *,
    sub: str,
    name: str,
    roles: list[str],
    auth_time: datetime | None,
    jti: str | None,
    amr: list[str] | None = None,
) -> dict[str, str]:
    now = datetime.now(UTC)
    kid = httpx.get(f"{issuer.url}/jwks").json()["keys"][0]["kid"]
    payload: dict[str, object] = {
        "iss": issuer.url,
        "sub": sub,
        "aud": issuer.audience,
        "iat": now,
        "exp": now + timedelta(minutes=10),
        "name": name,
        "roles": roles,
        "amr": [] if amr is None else amr,
    }
    if auth_time is not None:
        payload["auth_time"] = int(auth_time.timestamp())
    if jti is not None:
        payload["jti"] = jti
    tok = jwt.encode(payload, issuer.key, algorithm="RS256", headers={"kid": kid})
    return bearer(tok)


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    path = tmp_path / "runs"
    path.mkdir()
    add_run(path)
    return path


@pytest.fixture
def client(runs: Path, demo_issuer: DemoIssuer, fresh_database: Databases) -> TestClient:
    return TestClient(configured(runs, demo_issuer, fresh_database))


def test_0031_migration_upgrade_downgrade_and_constraints(postgres_admin: Connection) -> None:
    db_name, owner_url = _temp_db(postgres_admin, "0030")
    cfg = _alembic_config(owner_url)
    try:
        command.upgrade(cfg, "0031")
        with engine(owner_url).begin() as conn, conn.begin_nested() as sp:
            # 1. access_review requires round_id IS NULL AND execution_id IS NULL.
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text(
                        """
                        INSERT INTO public.report_exports (
                            round_id, execution_id, report_kind,
                            subject, issuer, name,
                            snapshot_json, snapshot_hash, pdf_sha256,
                            template_version, typst_version
                        ) VALUES (
                            1, NULL, 'access_review',
                            'dewi', 'https://idp.local', 'Dewi',
                            '{}'::jsonb, :h, :h, '1.0.0', '0.15.2'
                        )
                        """
                    ),
                    {"h": "a" * 64},
                )

            export_id = conn.execute(
                text(
                    """
                    INSERT INTO public.report_exports (
                        round_id, execution_id, report_kind,
                        subject, issuer, name,
                        snapshot_json, snapshot_hash, pdf_sha256,
                        template_version, typst_version
                    ) VALUES (
                        NULL, NULL, 'access_review',
                        'dewi', 'https://idp.local', 'Dewi',
                        '{}'::jsonb, :h, :h, '1.0.0', '0.15.2'
                    ) RETURNING id
                    """
                ),
                {"h": "a" * 64},
            ).scalar_one()

            # 2. electronic_signatures rejects wrong meaning for access_review.
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text(
                        """
                        INSERT INTO public.electronic_signatures (
                            report_export_id, record_type, signature_meaning,
                            content_hash, signer_subject, signer_issuer, signer_name,
                            auth_time, jti, is_demo
                        ) VALUES (
                            :eid, 'access_review', 'approved',
                            :h, 'dewi', 'https://idp.local', 'Dewi',
                            now(), 'jti-bad-meaning', false
                        )
                        """
                    ),
                    {"eid": export_id, "h": "b" * 64},
                )

            # 3. verify_electronic_signature_target rejects mismatched signer/issuer.
            with (
                pytest.raises(IntegrityError, match="target mismatch"),
                conn.begin_nested(),
            ):
                conn.execute(
                    text(
                        """
                        INSERT INTO public.electronic_signatures (
                            report_export_id, record_type, signature_meaning,
                            content_hash, signer_subject, signer_issuer, signer_name,
                            auth_time, jti, is_demo
                        ) VALUES (
                            :eid, 'access_review', 'reviewed',
                            :h, 'someone-else', 'https://idp.local', 'Other',
                            now(), 'jti-bad-signer', false
                        )
                        """
                    ),
                    {"eid": export_id, "h": "b" * 64},
                )

            # 4. Valid reviewed signature succeeds.
            conn.execute(
                text(
                    """
                    INSERT INTO public.electronic_signatures (
                        report_export_id, record_type, signature_meaning,
                        content_hash, signer_subject, signer_issuer, signer_name,
                        auth_time, jti, is_demo
                    ) VALUES (
                        :eid, 'access_review', 'reviewed',
                        :h, 'dewi', 'https://idp.local', 'Dewi',
                        now(), 'jti-ok', false
                    )
                    """
                ),
                {"eid": export_id, "h": "b" * 64},
            )
            sp.rollback()

        command.downgrade(cfg, "0030")
        with (
            engine(owner_url).begin() as conn,
            pytest.raises(IntegrityError),
            conn.begin_nested(),
        ):
            conn.execute(
                text(
                    """
                    INSERT INTO public.report_exports (
                        round_id, execution_id, report_kind,
                        subject, issuer, name,
                        snapshot_json, snapshot_hash, pdf_sha256,
                        template_version, typst_version
                    ) VALUES (
                        NULL, NULL, 'access_review',
                        'dewi', 'https://idp.local', 'Dewi',
                        '{}'::jsonb, :h, :h, '1.0.0', '0.15.2'
                    )
                    """
                ),
                {"h": "a" * 64},
            )

        command.upgrade(cfg, "0031")
    finally:
        engine(owner_url).dispose()
        postgres_admin.execute(text(f'DROP DATABASE IF EXISTS "{db_name}"'))


def test_jwt_observation_wired_on_read_and_write_routes_and_fail_open(
    runs: Path,
    client: TestClient,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
    caplog: pytest.LogCaptureFixture,
) -> None:
    ayu_headers = persona_token(demo_issuer, "ayu")
    dewi_headers = persona_token(demo_issuer, "dewi")

    # Read routes (GET /runs, GET /audit) record observations, deduplicated by TTL.
    assert client.get("/runs", headers=ayu_headers).status_code == 200
    assert client.get("/audit", headers=ayu_headers).status_code == 200
    # Write routes record observations for Ayu and Dewi.
    assert (
        client.post(
            "/equipment",
            headers=ayu_headers,
            json={"tag": "EQ-OBS-1", "name": "Observation Equipment"},
        ).status_code
        == 201
    )
    now = datetime.now(UTC)
    assert (
        client.post(
            "/audit/access-reviews/preview",
            headers=dewi_headers,
            json={
                "from_at": (now - timedelta(hours=1)).isoformat(),
                "to_at": now.isoformat(),
            },
        ).status_code
        == 200
    )

    with engine(fresh_database.app).connect() as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT subject, traceq_roles, is_demo FROM public.principal_role_observations"
                    " ORDER BY id ASC"
                )
            )
            .mappings()
            .all()
        )
    assert len(rows) == 2
    assert rows[0]["traceq_roles"] == sorted([DECIDING_ROLE, EXECUTING_ROLE])
    assert rows[0]["is_demo"] is True
    assert rows[1]["traceq_roles"] == [APPROVING_ROLE]

    # Fail-open when DB is unavailable during observation on a read route.
    bad_url = fresh_database.app.set(database="nonexistent_traceq_db_for_fail_open")
    app = configured(
        runs,
        demo_issuer,
        Databases(
            owner=fresh_database.owner,
            app=bad_url,
            worker=fresh_database.worker,
            auditor=fresh_database.auditor,
        ),
    )
    with caplog.at_level(logging.WARNING):
        # /runs reads from filesystem so it stays 200 even if observation DB fails.
        res = TestClient(app).get("/runs", headers=ayu_headers)
    assert res.status_code == 200
    assert "Failed to persist principal role observation" in caplog.text


def test_preview_validation_reconciliation_sod_and_system_actors(
    client: TestClient, demo_issuer: DemoIssuer, fresh_database: Databases
) -> None:
    headers = bearer(token(demo_issuer, decider=True))
    now = datetime.now(UTC)

    # 1. Reject from_at > to_at and to_at > db_now (422).
    assert (
        client.post(
            "/audit/access-reviews/preview",
            headers=headers,
            json={
                "from_at": now.isoformat(),
                "to_at": (now - timedelta(hours=1)).isoformat(),
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/audit/access-reviews/preview",
            headers=headers,
            json={
                "from_at": (now - timedelta(hours=1)).isoformat(),
                "to_at": (now + timedelta(hours=1)).isoformat(),
            },
        ).status_code
        == 422
    )

    # 2. Reject raw realm export (extra="forbid" -> 422) and >512 KB roster (413).
    assert (
        client.post(
            "/audit/access-reviews/preview",
            headers=headers,
            json={
                "from_at": (now - timedelta(days=1)).isoformat(),
                "to_at": now.isoformat(),
                "idp_roster": {
                    "schema_version": 1,
                    "issuer": demo_issuer.url,
                    "exported_at": now.isoformat(),
                    "credentials": [],
                    "users": [],
                },
            },
        ).status_code
        == 422
    )
    huge_payload = json.dumps(
        {
            "from_at": (now - timedelta(days=1)).isoformat(),
            "to_at": now.isoformat(),
            "review_note": "x" * (530 * 1024),
        }
    )
    assert (
        client.post(
            "/audit/access-reviews/preview",
            headers={**headers, "content-type": "application/json"},
            content=huge_payload,
        ).status_code
        == 413
    )

    # 3. Seed role observations, audit actions, and system/CLI actors directly in DB,
    # covering all 4 SoD pairs (Simultaneous + In-Period Role-Change) and (issuer, subject) key.
    app_db = engine(fresh_database.app)
    iss_a = demo_issuer.url
    iss_b = "https://other-idp.local"
    with transaction(app_db) as s:
        # Pair 1: (decider, approver) simultaneous in JWT.
        record_role_observation(
            s,
            Actor(subject="u-sim-1", issuer=iss_a, name="Sim One"),
            [DECIDING_ROLE, APPROVING_ROLE],
            is_demo=False,
        )
        # Pair 2: (executor, witness) in-period role change across two observations.
        record_role_observation(
            s,
            Actor(subject="u-chg-2", issuer=iss_a, name="Change Two"),
            [EXECUTING_ROLE],
            is_demo=False,
        )
        record_role_observation(
            s,
            Actor(subject="u-chg-2", issuer=iss_a, name="Change Two"),
            [WITNESSING_ROLE],
            is_demo=False,
        )
        # Pair 3: (executor, approver) role change between JWT observation and IdP roster.
        record_role_observation(
            s,
            Actor(subject="u-chg-3", issuer=iss_a, name="Change Three"),
            [EXECUTING_ROLE],
            is_demo=False,
        )
        # Pair 4: (witness, approver) simultaneous in IdP roster + disabled with activity!
        append(
            s,
            Actor(subject="u-sim-4", issuer=iss_a, name="Disabled Active"),
            "run imported",
            "run",
            "r-4",
        )
        # Same subject on different issuer: must stay separate and unmatched in iss_a roster.
        record_role_observation(
            s,
            Actor(subject="u-sim-1", issuer=iss_b, name="Other Issuer Sim One"),
            [DECIDING_ROLE],
            is_demo=False,
        )
        # System & CLI actors: excluded from human principals & SoD.
        append(
            s,
            Actor(subject="system:upload-worker", issuer="traceq", name="traceq upload worker"),
            "draft upload cancelled",
            "upload_job",
            "1",
        )
        append(
            s,
            Actor(subject="cli-operator", issuer="traceq-cli", name="TraceQ CLI"),
            "chain head exported",
            "audit_trail",
            "1",
        )

    with transaction(app_db) as s:
        db_now = s.execute(text("SELECT clock_timestamp()")).scalar_one()

    roster_fresh = {
        "schema_version": 1,
        "issuer": iss_a,
        "exported_at": db_now.isoformat(),
        "users": [
            {
                "subject": "u-chg-3",
                "display_name": "Change Three",
                "enabled": True,
                "roles": [APPROVING_ROLE],
            },
            {
                "subject": "u-sim-4",
                "display_name": "Disabled Active",
                "enabled": False,
                "roles": [WITNESSING_ROLE, APPROVING_ROLE],
            },
            {
                "subject": "u-dormant",
                "display_name": "Dormant User",
                "enabled": True,
                "roles": [DECIDING_ROLE],
            },
        ],
    }

    preview_res = client.post(
        "/audit/access-reviews/preview",
        headers=headers,
        json={
            "from_at": (db_now - timedelta(hours=1)).isoformat(),
            "to_at": db_now.isoformat(),
            "idp_roster": roster_fresh,
        },
    )
    assert preview_res.status_code == 200, preview_res.text
    body = preview_res.json()
    assert body["roster"]["stale"] is False
    assert len(body["roster"]["roster_sha256"]) == 64

    # System actors separated cleanly.
    assert {(a["issuer"], a["subject"]) for a in body["system_actors"]} == {
        ("traceq", "system:upload-worker"),
        ("traceq-cli", "cli-operator"),
    }
    assert all(p["issuer"] not in {"traceq", "traceq-cli"} for p in body["principals"])

    # Strict (issuer, subject) reconciliation & status flags.
    by_key = {(p["issuer"], p["subject"]): p for p in body["principals"]}
    assert (iss_a, "u-sim-1") in by_key and (iss_b, "u-sim-1") in by_key
    assert by_key[(iss_b, "u-sim-1")]["unmatched_in_roster"] is True
    assert by_key[(iss_a, "u-dormant")]["dormant"] is True
    assert by_key[(iss_a, "u-sim-4")]["disabled_with_activity"] is True
    assert by_key[(iss_a, "u-chg-3")]["role_mismatch"] is True

    # All 4 SoD pairs verified across Simultaneous vs In-Period Role-Change.
    found_pairs = {(f["role_a"], f["role_b"]): f["conflict_kind"] for f in body["sod_findings"]}
    assert set(found_pairs) == set(SOD_CONFLICT_PAIRS)
    assert found_pairs[(DECIDING_ROLE, APPROVING_ROLE)] == "simultaneous"
    assert found_pairs[(EXECUTING_ROLE, WITNESSING_ROLE)] == "in_period_role_change"
    assert found_pairs[(EXECUTING_ROLE, APPROVING_ROLE)] == "in_period_role_change"
    assert found_pairs[(WITNESSING_ROLE, APPROVING_ROLE)] == "simultaneous"

    # Stale roster (> 24h old) flags stale=True and changes content_hash.
    stale_roster = {**roster_fresh, "exported_at": (db_now - timedelta(hours=25)).isoformat()}
    stale_res = client.post(
        "/audit/access-reviews/preview",
        headers=headers,
        json={
            "from_at": (db_now - timedelta(hours=1)).isoformat(),
            "to_at": db_now.isoformat(),
            "idp_roster": stale_roster,
        },
    )
    assert stale_res.status_code == 200
    assert stale_res.json()["roster"]["stale"] is True
    assert stale_res.json()["content_hash"] != body["content_hash"]


def test_issue_sign_403_before_401_409_replay_and_pdf_download(
    runs: Path, client: TestClient, demo_issuer: DemoIssuer, fresh_database: Databases
) -> None:
    with transaction(engine(fresh_database.app)) as s:
        db_now = s.execute(text("SELECT clock_timestamp()")).scalar_one()

    from_iso = (db_now - timedelta(hours=1)).isoformat()
    to_iso = db_now.isoformat()

    preview = client.post(
        "/audit/access-reviews/preview",
        headers=persona_token(demo_issuer, "dewi"),
        json={"from_at": from_iso, "to_at": to_iso, "review_note": "Tinjauan rutin"},
    )
    assert preview.status_code == 200, preview.text
    content_hash = preview.json()["content_hash"]

    # 1. 403 checked BEFORE 401: non-approver with stale/missing auth_time gets 403, not 401.
    ayu_persona = next(p for p in PERSONAS if p.username == "ayu")
    ayu_stale = _custom_token(
        demo_issuer,
        sub=ayu_persona.subject,
        name=ayu_persona.name,
        roles=ayu_persona.roles,
        auth_time=None,
        jti=None,
    )
    r_403 = client.post(
        "/audit/access-reviews",
        headers=ayu_stale,
        json={
            "from_at": from_iso,
            "to_at": to_iso,
            "expected_content_hash": content_hash,
            "review_note": "Tinjauan rutin",
        },
    )
    assert r_403.status_code == 403

    # 2. Approver with missing/stale auth_time or missing jti gets 401.
    dewi_persona = next(p for p in PERSONAS if p.username == "dewi")
    dewi_stale = _custom_token(
        demo_issuer,
        sub=dewi_persona.subject,
        name=dewi_persona.name,
        roles=dewi_persona.roles,
        auth_time=datetime.now(UTC) - timedelta(minutes=10),
        jti=uuid.uuid4().hex,
    )
    r_401 = client.post(
        "/audit/access-reviews",
        headers=dewi_stale,
        json={
            "from_at": from_iso,
            "to_at": to_iso,
            "expected_content_hash": content_hash,
            "review_note": "Tinjauan rutin",
        },
    )
    assert r_401.status_code == 401
    assert r_401.headers["www-authenticate"].startswith(
        'Bearer error="insufficient_user_authentication"'
    )

    # 3. Lenient router still refuses missing auth_time/jti in domain layer (not skippable).
    principal = authenticate(
        Verifier(IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience))
    )
    lenient_app = FastAPI()
    lenient_app.include_router(
        access_review_router(
            engine(fresh_database.app),
            principal,
            fresh_auth=lambda who: who,
        )
    )
    lenient_client = TestClient(lenient_app)
    dewi_no_jti = _custom_token(
        demo_issuer,
        sub=dewi_persona.subject,
        name=dewi_persona.name,
        roles=dewi_persona.roles,
        auth_time=datetime.now(UTC),
        jti=None,
    )
    assert (
        lenient_client.post(
            "/audit/access-reviews",
            headers=dewi_no_jti,
            json={
                "from_at": from_iso,
                "to_at": to_iso,
                "expected_content_hash": content_hash,
                "review_note": "Tinjauan rutin",
            },
        ).status_code
        == 401
    )

    # 4. Mismatched expected_content_hash returns 409 and writes nothing.
    r_conflict = client.post(
        "/audit/access-reviews",
        headers=persona_token(demo_issuer, "dewi"),
        json={
            "from_at": from_iso,
            "to_at": to_iso,
            "expected_content_hash": "0" * 64,
            "review_note": "Tinjauan rutin",
        },
    )
    assert r_conflict.status_code == 409

    # 5. Valid sign succeeds (201) and writes report_exports + electronic_signatures + audit_trail.
    reusable_headers = _custom_token(
        demo_issuer,
        sub=dewi_persona.subject,
        name=dewi_persona.name,
        roles=dewi_persona.roles,
        auth_time=datetime.now(UTC),
        jti="fixed-jti-access-review-1",
        amr=["pwd"],
    )
    signed = client.post(
        "/audit/access-reviews",
        headers=reusable_headers,
        json={
            "from_at": from_iso,
            "to_at": to_iso,
            "expected_content_hash": content_hash,
            "review_note": "Tinjauan rutin",
        },
    )
    assert signed.status_code == 201, signed.text
    exp = signed.json()
    export_id = exp["id"]
    assert exp["electronic_signature"]["record_type"] == "access_review"
    assert exp["electronic_signature"]["signature_meaning"] == "reviewed"
    assert exp["electronic_signature"]["verified"] is True
    assert exp["electronic_signature"]["is_demo"] is False

    # Replay with same jti returns 409.
    replay = client.post(
        "/audit/access-reviews",
        headers=reusable_headers,
        json={
            "from_at": from_iso,
            "to_at": to_iso,
            "expected_content_hash": content_hash,
            "review_note": "Tinjauan rutin",
        },
    )
    assert replay.status_code == 409

    # Anchored audit_trail entry includes signature fields.
    audit_rows = client.get("/audit?record_type=access_review", headers=reusable_headers).json()
    assert len(audit_rows["items"]) == 1
    new_val = audit_rows["items"][0]["new_value"]
    assert new_val["signature_id"] == exp["electronic_signature"]["id"]
    assert new_val["signature_content_hash"] == content_hash
    assert new_val["signature_meaning"] == "reviewed"

    # 6. History listing & PDF download verified by check_rendered_pdf.
    listed = client.get("/audit/access-reviews", headers=reusable_headers)
    assert listed.status_code == 200
    assert listed.json()["items"][0]["id"] == export_id
    assert listed.json()["items"][0]["electronic_signature"]["verified"] is True

    pdf_res = client.get(
        f"/audit/access-reviews/{export_id}/pdf",
        headers=reusable_headers,
    )
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert pdf_res.content.startswith(b"%PDF-")
    check_rendered_pdf(
        pdf_res.content,
        exp["pdf_sha256"],
        stored_typst_version=exp["typst_version"],
    )

    # 7. Tampering snapshot_json flips verified=False and fails PDF download with 409.
    with engine(fresh_database.owner).begin() as c:
        c.execute(
            text("ALTER TABLE public.report_exports DISABLE TRIGGER report_exports_append_only")
        )
        c.execute(
            text(
                "UPDATE public.report_exports SET snapshot_json ="
                " jsonb_set(snapshot_json, '{review_note}', '\"tampered\"'::jsonb)"
                " WHERE id = :id"
            ),
            {"id": export_id},
        )
        c.execute(
            text("ALTER TABLE public.report_exports ENABLE TRIGGER report_exports_append_only")
        )

    tampered_list = client.get("/audit/access-reviews", headers=reusable_headers).json()
    assert tampered_list["items"][0]["electronic_signature"]["verified"] is False
    assert (
        client.get(
            f"/audit/access-reviews/{export_id}/pdf",
            headers=reusable_headers,
        ).status_code
        == 409
    )
