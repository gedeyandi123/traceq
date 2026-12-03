"""Read-only Audit Trail API (`GET /audit`) contract and integration tests."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from conftest import Databases, DemoIssuer
from fastapi.testclient import TestClient
from test_proposals_api import add_run, bearer, configured, token

from traceq.app.api import create_app
from traceq.audit import Actor, append
from traceq.db import engine, transaction


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    path = tmp_path / "runs"
    path.mkdir()
    add_run(path)
    return path


@pytest.fixture
def client(runs: Path, demo_issuer: DemoIssuer, fresh_database: Databases) -> TestClient:
    return TestClient(configured(runs, demo_issuer, fresh_database))


@pytest.fixture
def reader(demo_issuer: DemoIssuer) -> dict[str, str]:
    return bearer(token(demo_issuer, decider=False))


def _seed_entries(databases: Databases) -> list[int]:
    db = engine(databases.app)
    alice = Actor(subject="sub-alice", issuer="http://issuer.local", name="Alice Pratama")
    bob = Actor(subject="sub_bob%1", issuer="http://issuer.local", name="Budi_Santoso\\Lab")
    with transaction(db) as s:
        e1 = append(
            s,
            alice,
            "run imported",
            "run",
            "r-1",
            new={"proposals": 10},
        )
        e2 = append(
            s,
            bob,
            "decision recorded",
            "proposal",
            "p-10",
            old={"class": "covered"},
            new={"class": "gap"},
            reason="nilai di luar batas spesifikasi",
        )
        e3 = append(
            s,
            alice,
            "protocol submitted",
            "protocol",
            "proto-7",
            old={"status": "draft"},
            new={"status": "submitted"},
            reason="siap ditinjau",
        )
        e4 = append(
            s,
            bob,
            "decision recorded",
            "proposal",
            "p-11",
            old={"class": "partial"},
            new={"class": "covered"},
            reason="dokumen lampiran diverifikasi",
        )
    return [e1.id, e2.id, e3.id, e4.id]


@pytest.mark.db
def test_audit_requires_token_and_is_read_only(
    runs: Path, client: TestClient, reader: dict[str, str]
) -> None:
    unauthenticated = client.get("/audit")
    assert unauthenticated.status_code == 401
    assert unauthenticated.headers["www-authenticate"] == "Bearer"

    bare = TestClient(create_app(runs))
    assert bare.get("/audit").status_code == 401
    assert bare.get("/audit", headers=reader).status_code == 401

    post_res = client.post("/audit", headers=reader, json={})
    assert post_res.status_code == 405


@pytest.mark.db
def test_audit_query_validation_422(client: TestClient, reader: dict[str, str]) -> None:
    assert client.get("/audit?limit=0", headers=reader).status_code == 422
    assert client.get("/audit?limit=201", headers=reader).status_code == 422
    assert client.get("/audit?before_id=0", headers=reader).status_code == 422
    assert (
        client.get(
            "/audit?from_at=2026-11-28T12:00:00Z&to_at=2026-11-28T11:00:00Z",
            headers=reader,
        ).status_code
        == 422
    )


@pytest.mark.db
def test_audit_keyset_pagination_newest_first(
    client: TestClient, reader: dict[str, str], fresh_database: Databases
) -> None:
    ids = _seed_entries(fresh_database)

    page1 = client.get("/audit?limit=2", headers=reader)
    assert page1.status_code == 200, page1.text
    body1: dict[str, Any] = page1.json()
    assert [item["id"] for item in body1["items"]] == [ids[3], ids[2]]
    assert body1["has_more"] is True
    assert body1["next_before_id"] == ids[2]

    page2 = client.get(f"/audit?limit=2&before_id={body1['next_before_id']}", headers=reader)
    assert page2.status_code == 200, page2.text
    body2: dict[str, Any] = page2.json()
    assert [item["id"] for item in body2["items"]] == [ids[1], ids[0]]
    assert body2["has_more"] is False
    assert body2["next_before_id"] is None

    # Verify serialized shape of an entry with old/new/reason
    p10 = body2["items"][0]
    assert p10["actor"] == {
        "subject": "sub_bob%1",
        "issuer": "http://issuer.local",
        "name": "Budi_Santoso\\Lab",
    }
    assert p10["action"] == "decision recorded"
    assert p10["record_type"] == "proposal"
    assert p10["record_id"] == "p-10"
    assert p10["old_value"] == {"class": "covered"}
    assert p10["new_value"] == {"class": "gap"}
    assert p10["reason"] == "nilai di luar batas spesifikasi"
    assert isinstance(p10["chain_seq"], int) and p10["chain_seq"] >= 1
    assert len(p10["prev_hash"]) == 64
    assert len(p10["entry_hash"]) == 64
    assert p10["hash_scheme_version"] == 1
    assert body1["chain_head"]["chain_seq"] >= p10["chain_seq"]
    assert body1["chain_head"]["entry_id"] is not None
    assert len(body1["chain_head"]["entry_hash"]) == 64


@pytest.mark.db
def test_audit_filters_and_like_escaping(
    client: TestClient, reader: dict[str, str], fresh_database: Databases
) -> None:
    ids = _seed_entries(fresh_database)

    # Actor matches name case-insensitively
    by_name = client.get("/audit?actor=ALICE", headers=reader)
    assert by_name.status_code == 200
    assert [x["id"] for x in by_name.json()["items"]] == [ids[2], ids[0]]

    # Actor matches subject case-insensitively
    by_sub = client.get("/audit?actor=SUB-ALICE", headers=reader)
    assert by_sub.status_code == 200
    assert [x["id"] for x in by_sub.json()["items"]] == [ids[2], ids[0]]

    # Escapes %, _, and \ literally (must NOT act as SQL wildcards matching Alice)
    by_pct = client.get("/audit", params={"actor": "%1"}, headers=reader)
    assert by_pct.status_code == 200
    assert [x["id"] for x in by_pct.json()["items"]] == [ids[3], ids[1]]

    by_under = client.get("/audit", params={"actor": "Budi_S"}, headers=reader)
    assert by_under.status_code == 200
    assert [x["id"] for x in by_under.json()["items"]] == [ids[3], ids[1]]

    by_backslash = client.get("/audit", params={"actor": "\\Lab"}, headers=reader)
    assert by_backslash.status_code == 200
    assert [x["id"] for x in by_backslash.json()["items"]] == [ids[3], ids[1]]

    # Exact filters: action, record_type, record_id
    by_action = client.get("/audit", params={"action": "decision recorded"}, headers=reader)
    assert [x["id"] for x in by_action.json()["items"]] == [ids[3], ids[1]]

    by_type = client.get("/audit", params={"record_type": "protocol"}, headers=reader)
    assert [x["id"] for x in by_type.json()["items"]] == [ids[2]]

    by_id = client.get("/audit", params={"record_id": "p-10"}, headers=reader)
    assert [x["id"] for x in by_id.json()["items"]] == [ids[1]]

    # Blank query strings are ignored (returns all 4)
    blank = client.get(
        "/audit?actor=   &action=&record_type=&record_id=",
        headers=reader,
    )
    assert blank.status_code == 200
    assert len(blank.json()["items"]) == 4

    # Time range filtering (from_at, to_at)
    all_items = blank.json()["items"]
    oldest_at = datetime.fromisoformat(all_items[-1]["at"])
    newest_at = datetime.fromisoformat(all_items[0]["at"])

    after_oldest = client.get(
        "/audit",
        params={"from_at": (oldest_at + timedelta(microseconds=1)).isoformat()},
        headers=reader,
    )
    assert after_oldest.status_code == 200
    assert ids[0] not in [x["id"] for x in after_oldest.json()["items"]]

    before_newest = client.get(
        "/audit",
        params={"to_at": (newest_at - timedelta(microseconds=1)).isoformat()},
        headers=reader,
    )
    assert before_newest.status_code == 200
    assert ids[3] not in [x["id"] for x in before_newest.json()["items"]]

    future_only = client.get(
        "/audit",
        params={"from_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat()},
        headers=reader,
    )
    assert future_only.status_code == 200
    future_body = future_only.json()
    assert future_body["items"] == []
    assert future_body["has_more"] is False
    assert future_body["next_before_id"] is None
    assert future_body["chain_head"]["chain_seq"] == 4


@pytest.mark.db
def test_audit_integrity_endpoint_reports_valid_broken_and_empty_chain(
    client: TestClient, reader: dict[str, str], fresh_database: Databases
) -> None:
    empty_res = client.get("/audit/integrity", headers=reader)
    assert empty_res.status_code == 200, empty_res.text
    assert empty_res.json() == {
        "in_db_chain_valid": True,
        "checked_rows": 0,
        "head_chain_seq": 0,
        "head_entry_hash": "0" * 64,
        "first_broken_seq": None,
        "off_db_anchor_checked": False,
    }


@pytest.mark.db
def test_audit_integrity_endpoint_detects_tampering_and_coalesces_cache(
    runs: Path, demo_issuer: DemoIssuer, reader: dict[str, str], fresh_database: Databases
) -> None:
    from sqlalchemy import text

    from traceq.audit.api import create_router as audit_router
    from traceq.identity import IdentitySettings, Verifier, authenticate

    ids = _seed_entries(fresh_database)
    assert len(ids) == 4

    # No-cache router for deterministic valid/tampered verification.
    from fastapi import Depends, FastAPI

    verifier = Verifier(IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience))
    principal = authenticate(verifier)
    no_cache_app = FastAPI()
    no_cache_app.include_router(
        audit_router(engine(fresh_database.app), integrity_cache_ttl_seconds=0.0),
        dependencies=[Depends(principal)],
    )
    no_cache_client = TestClient(no_cache_app)

    valid_res = no_cache_client.get("/audit/integrity", headers=reader)
    assert valid_res.status_code == 200, valid_res.text
    valid_body = valid_res.json()
    assert valid_body["in_db_chain_valid"] is True
    assert valid_body["checked_rows"] == 4
    assert valid_body["head_chain_seq"] == 4
    assert valid_body["first_broken_seq"] is None
    assert valid_body["off_db_anchor_checked"] is False

    # Short-TTL cached router returns cached result within 10s.
    cached_app = FastAPI()
    cached_app.include_router(
        audit_router(engine(fresh_database.app), integrity_cache_ttl_seconds=10.0),
        dependencies=[Depends(principal)],
    )
    cached_client = TestClient(cached_app)
    first_cached = cached_client.get("/audit/integrity", headers=reader)
    assert first_cached.status_code == 200
    assert first_cached.json()["checked_rows"] == 4

    # Tamper row 2 as owner (bypassing app role): uncached sees break, cached sees prior value.
    with engine(fresh_database.owner).begin() as c:
        c.execute(text("ALTER TABLE public.audit_trail DISABLE TRIGGER audit_trail_append_only"))
        c.execute(text("UPDATE public.audit_trail SET reason = 'tampered' WHERE chain_seq = 2"))
        c.execute(text("ALTER TABLE public.audit_trail ENABLE TRIGGER audit_trail_append_only"))

    second_cached = cached_client.get("/audit/integrity", headers=reader)
    assert second_cached.status_code == 200
    assert second_cached.json()["in_db_chain_valid"] is True

    broken_res = no_cache_client.get("/audit/integrity", headers=reader)
    assert broken_res.status_code == 200, broken_res.text
    broken_body = broken_res.json()
    assert broken_body["in_db_chain_valid"] is False
    assert broken_body["first_broken_seq"] == 2
    assert broken_body["off_db_anchor_checked"] is False
