"""DB integration tests for Audit Trail Phase 3 Slice 1a (#545, Part of #543)."""

from __future__ import annotations

import itertools
import json
import logging
import threading
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from conftest import ADMIN_URL, Databases, DemoIssuer
from fastapi.testclient import TestClient
from sqlalchemy import URL, Connection, create_engine, make_url, text
from sqlalchemy.exc import DBAPIError, ProgrammingError
from sqlalchemy.orm import Session
from test_execution_completion_api import _record_pass_for_all_rows
from test_execution_results_api import _start_execution
from test_missed_numbers_api import COMPLETENESS
from test_proposals_api import RUN_ID, bearer, configured, token
from test_protocol_approval_api import persona_token
from test_protocol_submission_api import R002
from test_test_step_proposals import add_drafted_run

from traceq.audit import (
    GENESIS_PREV_HASH,
    Actor,
    RoleObservationRecorder,
    append,
    compute_entry_hash,
    entries,
    record_role_observation,
    verify_chain,
)
from traceq.db import OWNER_ROLE, engine, transaction
from traceq.db.database import HERE as DB_HERE
from traceq.identity import APPROVING_ROLE, DECIDING_ROLE, EXECUTING_ROLE, WITNESSING_ROLE
from traceq.uploads import store

ALICE = Actor(subject="sub-alice", issuer="http://127.0.0.1:9000", name="Alice Pratama")


def _alembic_config(owner_url: URL) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(DB_HERE / "migrations"))
    cfg.attributes["url"] = owner_url
    return cfg


def _temp_db(postgres_admin: Connection, target_rev: str) -> tuple[str, URL]:
    name = f"traceq_0030_{uuid4().hex[:12]}"
    postgres_admin.execute(text(f'CREATE DATABASE "{name}" OWNER {OWNER_ROLE}'))
    owner_url = make_url(ADMIN_URL).set(database=name, username=OWNER_ROLE, password=OWNER_ROLE)
    command.upgrade(_alembic_config(owner_url), target_rev)
    return name, owner_url


# --- Roles, grants & triggers -----------------------------------------------------------


def test_0030_roles_grants_and_triggers(fresh_database: Databases) -> None:
    with transaction(engine(fresh_database.app)) as s:
        entry = append(s, ALICE, "run imported", "run", "r-1", new={"proposals": 4})
        assert entry.chain_seq == 1
        assert entry.prev_hash == GENESIS_PREV_HASH
        assert entry.hash_scheme_version == 1

    # traceq_auditor can read audit_trail and principal_role_observations, nothing else.
    with engine(fresh_database.auditor).connect() as c:
        rows = c.execute(text("SELECT chain_seq, entry_hash FROM audit_trail")).all()
        assert len(rows) == 1
        assert c.execute(text("SELECT count(*) FROM principal_role_observations")).scalar_one() == 0

    for stmt in (
        "INSERT INTO audit_trail (subject, issuer, name, action, record_type, record_id)"
        " VALUES ('s', 'i', 'n', 'a', 't', '1')",
        "UPDATE audit_trail SET reason = 'x'",
        "DELETE FROM audit_trail",
        "TRUNCATE audit_trail",
        "INSERT INTO principal_role_observations (subject, issuer, name) VALUES ('s', 'i', 'n')",
    ):
        with (
            pytest.raises(ProgrammingError, match="permission denied"),
            engine(fresh_database.auditor).begin() as c,
        ):
            c.execute(text(stmt))

    # Zero privileges (not even SELECT / FOR SHARE) on audit_trail_chain_head for non-owners.
    for role_url in (fresh_database.app, fresh_database.worker, fresh_database.auditor):
        for sql in (
            "SELECT * FROM audit_trail_chain_head",
            "SELECT 1 FROM audit_trail_chain_head WHERE id = 1 FOR SHARE",
            "UPDATE audit_trail_chain_head SET last_seq = 0",
        ):
            with (
                pytest.raises(ProgrammingError, match="permission denied"),
                engine(role_url).begin() as c,
            ):
                c.execute(text(sql))

    # Owner cannot DELETE or TRUNCATE audit_trail_chain_head (refuse_change trigger).
    for sql in (
        "DELETE FROM audit_trail_chain_head",
        "TRUNCATE audit_trail_chain_head",
    ):
        with (
            pytest.raises(DBAPIError, match="append-only"),
            engine(fresh_database.owner).begin() as c,
        ):
            c.execute(text(sql))

    # principal_role_observations is append-only for app and owner.
    with transaction(engine(fresh_database.app)) as s:
        obs = record_role_observation(s, ALICE, [DECIDING_ROLE, "default-roles"], is_demo=True)
        assert obs.traceq_roles == (DECIDING_ROLE,)
        assert obs.other_roles_count == 1
    for sql in (
        "UPDATE principal_role_observations SET name = 'x'",
        "DELETE FROM principal_role_observations",
        "TRUNCATE principal_role_observations",
    ):
        with (
            pytest.raises(ProgrammingError, match="permission denied"),
            engine(fresh_database.app).begin() as c,
        ):
            c.execute(text(sql))
        with (
            pytest.raises(DBAPIError, match="append-only"),
            engine(fresh_database.owner).begin() as c,
        ):
            c.execute(text(sql))


# --- Backfill & round-trip migrations ---------------------------------------------------


def test_0030_empty_db_backfill_and_downgrade_roundtrip(postgres_admin: Connection) -> None:
    name, owner_url = _temp_db(postgres_admin, "0029")
    db_engine = create_engine(owner_url)
    try:
        cfg = _alembic_config(owner_url)
        command.upgrade(cfg, "0030")

        with db_engine.connect() as c:
            head = c.execute(
                text("SELECT id, last_seq, last_entry_id, last_hash FROM audit_trail_chain_head")
            ).one()
            assert tuple(head) == (1, 0, None, GENESIS_PREV_HASH)

        with Session(db_engine) as s, s.begin():
            res = verify_chain(s)
            assert res.valid is True
            assert res.checked_rows == 0
            assert res.head_chain_seq == 0
            assert res.head_entry_id is None
            assert res.head_entry_hash == GENESIS_PREV_HASH

        # Clean downgrade to 0029 and re-upgrade to 0030.
        command.downgrade(cfg, "0029")
        command.upgrade(cfg, "0030")
        with Session(db_engine) as s, s.begin():
            assert verify_chain(s).valid is True
    finally:
        db_engine.dispose()
        postgres_admin.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def test_0030_non_empty_backfill_orders_by_id_and_re_enables_trigger(
    postgres_admin: Connection,
) -> None:
    name, owner_url = _temp_db(postgres_admin, "0029")
    db_engine = create_engine(owner_url)
    try:
        with db_engine.begin() as c:
            c.execute(
                text(
                    "INSERT INTO audit_trail"
                    " (subject, issuer, name, action, record_type, record_id,"
                    "  old_value, new_value, reason)"
                    " VALUES"
                    " ('s1', 'i1', 'Budi – 1', 'run imported', 'run', 'r1',"
                    '  NULL, \'{"z": 1, "aa": 2}\'::jsonb, NULL),'
                    " ('s2', 'i1', 'Citra', 'decision recorded', 'proposal', 'p1',"
                    "  '{\"amt\": 1.50}'::jsonb, 'null'::jsonb, ''),"
                    " ('s3', 'i2', 'Dewi', 'protocol started', 'protocol', 'pr1',"
                    "  '\"\"'::jsonb, NULL, 'alasan – ok')"
                )
            )

        command.upgrade(_alembic_config(owner_url), "0030")

        with db_engine.connect() as c:
            seqs = c.execute(text("SELECT id, chain_seq FROM audit_trail ORDER BY id ASC")).all()
            assert [r[1] for r in seqs] == [1, 2, 3]
            head = c.execute(
                text("SELECT last_seq, last_entry_id, last_hash FROM audit_trail_chain_head")
            ).one()
            last_row = c.execute(
                text("SELECT id, entry_hash FROM audit_trail WHERE chain_seq = 3")
            ).one()
            assert head[0] == 3
            assert head[1] == last_row[0]
            assert head[2] == last_row[1]

            # audit_trail_append_only trigger must be enabled ('O').
            enabled = c.execute(
                text(
                    "SELECT tgenabled FROM pg_trigger"
                    " WHERE tgrelid = 'audit_trail'::regclass"
                    " AND tgname = 'audit_trail_append_only'"
                )
            ).scalar_one()
            assert enabled == "O"

        with Session(db_engine) as s, s.begin():
            res = verify_chain(s)
            assert res.valid is True
            assert res.checked_rows == 3
            assert res.head_chain_seq == 3

        # Trigger refuses owner UPDATE/DELETE after backfill.
        with pytest.raises(DBAPIError, match="append-only"), db_engine.begin() as c:
            c.execute(text("UPDATE audit_trail SET reason = 'rewritten'"))
    finally:
        db_engine.dispose()
        postgres_admin.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


# --- SQL / Python parity & hardening ----------------------------------------------------


def test_sql_python_parity_under_asia_jakarta_and_edge_cases(fresh_database: Databases) -> None:
    with engine(fresh_database.app).begin() as c:
        c.execute(text("SET LOCAL TIME ZONE 'Asia/Jakarta'"))
        c.execute(
            text(
                "INSERT INTO audit_trail"
                " (subject, issuer, name, action, record_type, record_id,"
                "  old_value, new_value, reason)"
                " VALUES"
                " ('s1', 'i1', 'Budi – QA', 'act', 'rec', '1',"
                '  \'{"z": 1, "aa": 2, "amt": 1.50}\'::jsonb,'
                "  '{\"note\": \"– en-dash\"}', ''),"
                " ('s2', 'i1', 'Ayu', 'act', 'rec', '2',"
                "  NULL, 'null'::jsonb, NULL),"
                " ('s3', 'i1', 'Citra', 'act', 'rec', '3',"
                "  '\"\"'::jsonb, '{\"k\": \"\"}'::jsonb, 'unicode – €')"
            )
        )

    with Session(engine(fresh_database.auditor)) as s, s.begin():
        s.execute(text("SET LOCAL TIME ZONE 'Asia/Jakarta'"))
        # Test small batch_size=2 to exercise multi-batch streaming.
        result = verify_chain(s, batch_size=2, statement_timeout_ms=5000)
        assert result.valid is True
        assert result.checked_rows == 3
        assert result.head_chain_seq == 3

    # Verify SQL compute_audit_trail_entry_hash matches Python compute_entry_hash per row.
    with engine(fresh_database.owner).connect() as c:
        c.execute(text("SET TIME ZONE 'Asia/Jakarta'"))
        rows = (
            c.execute(
                text(
                    "SELECT id, at, subject, issuer, name, action, record_type, record_id,"
                    " old_value::text AS old_value_text, new_value::text AS new_value_text,"
                    " reason, chain_seq, prev_hash, entry_hash, hash_scheme_version,"
                    " public.compute_audit_trail_entry_hash("
                    "   hash_scheme_version, chain_seq, prev_hash, id, at, subject, issuer,"
                    "   name, action, record_type, record_id, old_value, new_value, reason"
                    " ) AS sql_hash"
                    " FROM public.audit_trail ORDER BY chain_seq ASC"
                )
            )
            .mappings()
            .all()
        )
        assert len(rows) == 3
        for r in rows:
            py_hash = compute_entry_hash(
                hash_scheme_version=int(r["hash_scheme_version"]),
                chain_seq=int(r["chain_seq"]),
                prev_hash=str(r["prev_hash"]),
                entry_id=int(r["id"]),
                at=r["at"],
                subject=str(r["subject"]),
                issuer=str(r["issuer"]),
                name=str(r["name"]),
                action=str(r["action"]),
                record_type=str(r["record_type"]),
                record_id=str(r["record_id"]),
                old_value_text=r["old_value_text"],
                new_value_text=r["new_value_text"],
                reason=r["reason"],
            )
            assert py_hash == r["entry_hash"] == r["sql_hash"]


def test_forged_caller_fields_overwritten_and_pg_temp_hijack_refused(
    fresh_database: Databases,
) -> None:
    with engine(fresh_database.app).begin() as c:
        # Attempt pg_temp hijacking of chain head table, hash function, and clock_timestamp.
        c.execute(
            text(
                "CREATE TEMP TABLE audit_trail_chain_head ("
                " id integer, last_seq bigint, last_entry_id bigint,"
                " last_hash text, updated_at timestamptz"
                ");"
                "INSERT INTO pg_temp.audit_trail_chain_head"
                " VALUES (1, 999, NULL, repeat('f', 64), '2000-01-01T00:00:00Z');"
                "CREATE FUNCTION pg_temp.compute_audit_trail_entry_hash("
                " integer, bigint, text, bigint, timestamptz, text, text, text,"
                " text, text, text, jsonb, jsonb, text"
                ") RETURNS text LANGUAGE sql AS $$ SELECT repeat('e', 64) $$;"
                "CREATE FUNCTION pg_temp.clock_timestamp() RETURNS timestamptz"
                " LANGUAGE sql AS $$ SELECT '2000-01-01T00:00:00Z'::timestamptz $$;"
            )
        )
        row = (
            c.execute(
                text(
                    "INSERT INTO audit_trail"
                    " (at, chain_seq, prev_hash, entry_hash, hash_scheme_version,"
                    "  subject, issuer, name, action, record_type, record_id)"
                    " VALUES"
                    " ('2000-01-01T00:00:00Z', 777, repeat('a', 64), repeat('b', 64), 99,"
                    "  'sub', 'iss', 'Name', 'act', 'rec', '1')"
                    " RETURNING chain_seq, prev_hash, entry_hash, hash_scheme_version, at"
                )
            )
            .mappings()
            .one()
        )
        assert row["chain_seq"] == 1
        assert row["prev_hash"] == GENESIS_PREV_HASH
        assert row["entry_hash"] != "e" * 64 and row["entry_hash"] != "b" * 64
        assert row["hash_scheme_version"] == 1
        assert row["at"] > datetime(2020, 1, 1, tzinfo=UTC)

    with Session(engine(fresh_database.auditor)) as s, s.begin():
        res = verify_chain(s)
        assert res.valid is True
        assert res.checked_rows == 1


# --- Concurrency & tamper detection -----------------------------------------------------


def test_concurrent_inserts_app_and_worker_gapless_and_monotonic(
    fresh_database: Databases,
) -> None:
    app_db = engine(fresh_database.app)
    worker_db = engine(fresh_database.worker)
    n_threads = 6
    inserts_per_thread = 5
    barrier = threading.Barrier(n_threads)
    errors: list[BaseException] = []

    def run_worker(idx: int) -> None:
        db = app_db if idx % 2 == 0 else worker_db
        actor = Actor(subject=f"sub-{idx}", issuer="http://idp", name=f"Worker {idx}")
        try:
            barrier.wait(timeout=10)
            for j in range(inserts_per_thread):
                with transaction(db) as s:
                    append(
                        s,
                        actor,
                        "concurrent test",
                        "test_rec",
                        f"{idx}-{j}",
                        new={"idx": idx, "j": j},
                    )
        except BaseException as exc:  # pragma: no cover - surfaced by assertion below
            errors.append(exc)

    threads = [threading.Thread(target=run_worker, args=(i,)) for i in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)

    assert not errors, errors

    with transaction(app_db) as s:
        all_rows = entries(s)
    all_rows.sort(key=lambda e: e.chain_seq)
    expected_total = n_threads * inserts_per_thread
    assert [e.chain_seq for e in all_rows] == list(range(1, expected_total + 1))
    for prev_row, cur_row in itertools.pairwise(all_rows):
        assert cur_row.at >= prev_row.at
        assert cur_row.prev_hash == prev_row.entry_hash

    with Session(engine(fresh_database.auditor)) as s, s.begin():
        res = verify_chain(s)
        assert res.valid is True
        assert res.checked_rows == expected_total


def test_dba_tamper_update_detected_by_verify_chain(fresh_database: Databases) -> None:
    with transaction(engine(fresh_database.app)) as s:
        for i in range(4):
            append(s, ALICE, "step", "rec", str(i), new={"i": i})

    with Session(engine(fresh_database.auditor)) as s, s.begin():
        assert verify_chain(s).valid is True

    with engine(fresh_database.owner).begin() as c:
        c.execute(text("ALTER TABLE audit_trail DISABLE TRIGGER audit_trail_append_only"))
        c.execute(text("UPDATE audit_trail SET reason = 'dba-tampered' WHERE chain_seq = 2"))
        c.execute(text("ALTER TABLE audit_trail ENABLE TRIGGER audit_trail_append_only"))

    with Session(engine(fresh_database.auditor)) as s, s.begin():
        res = verify_chain(s)
        assert res.valid is False
        assert res.first_broken_seq == 2
        assert res.checked_rows == 1


@pytest.mark.parametrize("delete_seq", [1, 2])
def test_dba_tamper_delete_detected_by_verify_chain(
    fresh_database: Databases, delete_seq: int
) -> None:
    with transaction(engine(fresh_database.app)) as s:
        for i in range(4):
            append(s, ALICE, "step", "rec", str(i), new={"i": i})

    with engine(fresh_database.owner).begin() as c:
        c.execute(text("ALTER TABLE audit_trail DISABLE TRIGGER audit_trail_append_only"))
        c.execute(text("DELETE FROM audit_trail WHERE chain_seq = :seq"), {"seq": delete_seq})
        c.execute(text("ALTER TABLE audit_trail ENABLE TRIGGER audit_trail_append_only"))

    with Session(engine(fresh_database.auditor)) as s, s.begin():
        res = verify_chain(s)
        assert res.valid is False
        assert res.first_broken_seq == delete_seq


# --- Leaf-lock invariant for reap_stale_queued_uploads & interrupted() ------------------


def test_reap_and_interrupted_multiple_jobs_and_concurrent_uploads(
    fresh_database: Databases,
) -> None:
    app_db = engine(fresh_database.app)
    worker_db = engine(fresh_database.worker)
    owner_db = engine(fresh_database.owner)

    # 1. Multiple stale queued jobs reaped cleanly.
    with transaction(app_db) as s:
        j1 = store.accept(
            s,
            ALICE,
            equipment="TP-201",
            rev=0,
            sha256="1" * 64,
            size_bytes=100,
            pages=1,
            estimate=Decimal("0.010000"),
            ceiling=Decimal("10.000000"),
        )
        j2 = store.accept(
            s,
            ALICE,
            equipment="TP-201",
            rev=1,
            sha256="2" * 64,
            size_bytes=100,
            pages=1,
            estimate=Decimal("0.020000"),
            ceiling=Decimal("10.000000"),
        )
    with transaction(owner_db) as s:
        s.execute(text("UPDATE upload_jobs SET at = clock_timestamp() - interval '30 minutes'"))
    with transaction(app_db) as s:
        reaped = store.reap_queued(s)
        assert [j.id for j in reaped] == [j1.id, j2.id]
        assert store.budget(s) == (Decimal("0.000000"), Decimal("0.000000"))

    # 2. Multiple running jobs marked interrupted() in one transaction (leaf-lock order).
    with transaction(app_db) as s:
        r1 = store.accept(
            s,
            ALICE,
            equipment="TP-201",
            rev=2,
            sha256="3" * 64,
            size_bytes=100,
            pages=1,
            estimate=Decimal("0.030000"),
            ceiling=Decimal("10.000000"),
        )
        r2 = store.accept(
            s,
            ALICE,
            equipment="TP-201",
            rev=3,
            sha256="4" * 64,
            size_bytes=100,
            pages=1,
            estimate=Decimal("0.040000"),
            ceiling=Decimal("10.000000"),
        )
    with transaction(worker_db) as s:
        assert store.claim_next(s) is not None
        assert store.claim_next(s) is not None
    with transaction(worker_db) as s:
        interrupted_jobs = store.interrupted(s)
        assert [j.id for j in interrupted_jobs] == [r1.id, r2.id]
        assert store.budget(s) == (Decimal("0.000000"), Decimal("0.070000"))

    # 3. Concurrent upload accept + reap_queued: zero AB-BA deadlocks across iterations.
    errors: list[BaseException] = []
    for round_idx in range(5):
        with transaction(app_db) as s:
            store.accept(
                s,
                ALICE,
                equipment="TP-201",
                rev=10 + round_idx * 2,
                sha256=f"{round_idx:064x}",
                size_bytes=100,
                pages=1,
                estimate=Decimal("0.010000"),
                ceiling=Decimal("10.000000"),
            )
        with transaction(owner_db) as s:
            s.execute(
                text(
                    "UPDATE upload_jobs SET at = clock_timestamp() - interval '30 minutes'"
                    " WHERE status = 'queued'"
                )
            )
        barrier = threading.Barrier(2)

        def do_reap(sync_barrier: threading.Barrier = barrier) -> None:
            try:
                sync_barrier.wait(timeout=10)
                with transaction(app_db) as s:
                    store.reap_queued(s)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        def do_accept(r_idx: int = round_idx, sync_barrier: threading.Barrier = barrier) -> None:
            try:
                sync_barrier.wait(timeout=10)
                with transaction(app_db) as s:
                    store.accept(
                        s,
                        ALICE,
                        equipment="TP-202",
                        rev=r_idx,
                        sha256=f"{(100 + r_idx):064x}",
                        size_bytes=100,
                        pages=1,
                        estimate=Decimal("0.010000"),
                        ceiling=Decimal("10.000000"),
                    )
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        t1 = threading.Thread(target=do_reap)
        t2 = threading.Thread(target=do_accept)
        t1.start()
        t2.start()
        t1.join(timeout=15)
        t2.join(timeout=15)

    assert not errors, errors
    with Session(engine(fresh_database.auditor)) as s, s.begin():
        assert verify_chain(s).valid is True


# --- RoleObservationRecorder ------------------------------------------------------------


def test_role_observation_recorder_dedup_transitions_ttl_lru_and_fail_open(
    fresh_database: Databases, caplog: pytest.LogCaptureFixture
) -> None:
    now = [1000.0]
    recorder = RoleObservationRecorder(
        engine(fresh_database.app),
        max_entries=2,
        ttl_seconds=900.0,
        clock=lambda: now[0],
    )
    alice_idp2 = Actor(subject=ALICE.subject, issuer="https://other.idp", name=ALICE.name)
    bob = Actor(subject="sub-bob", issuer=ALICE.issuer, name="Bob")
    citra = Actor(subject="sub-citra", issuer=ALICE.issuer, name="Citra")

    # Rapid A -> B -> A within TTL must NEVER drop the return to A.
    assert recorder.observe(ALICE, [DECIDING_ROLE, "offline_access"], is_demo=False) is True
    now[0] += 10.0
    # Identical state within TTL -> deduped.
    assert recorder.observe(ALICE, [DECIDING_ROLE, "default-roles"], is_demo=False) is False
    now[0] += 10.0
    # Transition A -> B -> A within TTL.
    assert recorder.observe(ALICE, [APPROVING_ROLE], is_demo=False) is True
    now[0] += 10.0
    assert recorder.observe(ALICE, [DECIDING_ROLE], is_demo=False) is True

    # Different issuer with same subject is isolated.
    assert recorder.observe(alice_idp2, [EXECUTING_ROLE], is_demo=False) is True

    # Cache capacity max_entries=2: [ALICE, alice_idp2]; adding bob evicts ALICE.
    assert recorder.observe(bob, [WITNESSING_ROLE], is_demo=True) is True
    # ALICE was evicted, so observing ALICE again with the same roles persists a new row.
    assert recorder.observe(ALICE, [DECIDING_ROLE], is_demo=False) is True
    # Adding citra evicts bob (since ALICE's re-insert evicted alice_idp2).
    assert recorder.observe(citra, [], is_demo=False) is True

    # TTL expiry forces fresh observation.
    now[0] += 901.0
    assert recorder.observe(citra, [], is_demo=False) is True

    with engine(fresh_database.auditor).connect() as c:
        alice_rows = (
            c.execute(
                text(
                    "SELECT traceq_roles FROM principal_role_observations"
                    " WHERE issuer = :iss AND subject = :sub ORDER BY id ASC"
                ),
                {"iss": ALICE.issuer, "sub": ALICE.subject},
            )
            .scalars()
            .all()
        )
        assert alice_rows == [
            [DECIDING_ROLE],
            [APPROVING_ROLE],
            [DECIDING_ROLE],
            [DECIDING_ROLE],
        ]

    # DB failure fails open with structured warning and does not poison cache.
    bad_engine = create_engine(
        "postgresql+psycopg://bad:bad@127.0.0.1:5432/nonexistent_db",
        connect_args={"connect_timeout": 1},
    )
    try:
        failing = RoleObservationRecorder(bad_engine, clock=lambda: now[0])
        with caplog.at_level(logging.WARNING):
            assert failing.observe(ALICE, [DECIDING_ROLE], is_demo=False) is False
        assert "Failed to persist principal role observation" in caplog.text
    finally:
        bad_engine.dispose()


# --- Transitive signature anchoring across all 5 signed actions -------------------------


def test_transitive_signature_anchoring_all_five_signed_actions(
    tmp_path: Path, demo_issuer: DemoIssuer, fresh_database: Databases
) -> None:
    runs = tmp_path / "runs"
    runs.mkdir()
    add_drafted_run(runs)
    (runs / RUN_ID / "completeness.json").write_text(json.dumps(COMPLETENESS), encoding="utf-8")

    client = TestClient(configured(runs, demo_issuer, fresh_database))
    decider = bearer(token(demo_issuer, decider=True))
    witness = persona_token(demo_issuer, "eko")

    # 1. protocol_submission + 2. protocol_approval + start execution
    ex = _start_execution(client, decider, persona_token(demo_issuer, "dewi"))
    ex_id = ex["id"]

    # Record pass attempts for all rows, then 3. witness_confirmation on R002
    _record_pass_for_all_rows(client, decider, ex)
    exec_view = client.get(f"/runs/{RUN_ID}/execution", headers=decider)
    assert exec_view.status_code == 200, exec_view.text
    r002_row = next(row for row in exec_view.json()["rows"] if row["requirement"] == R002)
    latest_v = r002_row["attempts"][0]["latest"]
    wit_res = client.post(
        f"/executions/{ex_id}/rows/{R002}/attempts/1/witness",
        headers=witness,
        json={"version_number": latest_v["version"], "version_hash": latest_v["version_hash"]},
    )
    assert wit_res.status_code == 201, wit_res.text

    # 4. deviation_closure (fresh token for Dewi)
    dev_res = client.post(
        f"/executions/{ex_id}/deviations",
        headers=decider,
        json={"description": "Sensor drift check"},
    )
    assert dev_res.status_code == 201, dev_res.text
    dev_id = dev_res.json()["deviations"][0]["id"]
    inv_res = client.post(
        f"/executions/{ex_id}/deviations/{dev_id}/investigations",
        headers=decider,
        json={
            "investigation": "Loose connector; zero product or batch impact.",
            "deviation_class": "minor",
        },
    )
    assert inv_res.status_code == 201, inv_res.text
    sub_dev_res = client.post(
        f"/executions/{ex_id}/deviations/{dev_id}/submit",
        headers=decider,
    )
    assert sub_dev_res.status_code == 200, sub_dev_res.text
    d_sub = sub_dev_res.json()["deviations"][0]
    close_res = client.post(
        f"/executions/{ex_id}/deviations/{dev_id}/close",
        headers=persona_token(demo_issuer, "dewi"),
        json={
            "expected_event_id": d_sub["events"][-1]["id"],
            "expected_investigation_version": d_sub["investigations"][-1]["version"],
            "expected_content_hash": d_sub["closure_content_hash"],
        },
    )
    assert close_res.status_code == 200, close_res.text

    # 5. qualification_report (fresh token for Dewi)
    comp_res = client.post(f"/executions/{ex_id}/complete", headers=decider)
    assert comp_res.status_code == 200, comp_res.text
    completed = comp_res.json()
    rep_res = client.post(
        f"/executions/{ex_id}/qualification-reports",
        headers=persona_token(demo_issuer, "dewi"),
        json={
            "conclusion_note": "Semua syarat terpenuhi",
            "expected_revision_number": 1,
            "expected_execution_copy_hash": completed["copy_hash"],
        },
    )
    assert rep_res.status_code == 201, rep_res.text

    expected_actions = {
        "protocol submitted": "protocol_submission",
        "protocol approved": "protocol_approval",
        "witness confirmed": "witness_confirmation",
        "deviation closed": "deviation_closure",
        "qualification report approved": "qualification_report",
    }

    with transaction(engine(fresh_database.app)) as s:
        audit_by_action = {e.action: e for e in entries(s) if e.action in expected_actions}
        assert set(audit_by_action) == set(expected_actions)
        sig_rows = (
            s.execute(
                text(
                    "SELECT id, record_type, signature_meaning, content_hash, auth_time, is_demo"
                    " FROM electronic_signatures"
                )
            )
            .mappings()
            .all()
        )
        sigs_by_id = {int(r["id"]): r for r in sig_rows}

    for action_name, expected_rt in expected_actions.items():
        nv: Any = audit_by_action[action_name].new_value
        assert isinstance(nv, dict)
        sig_id = nv["signature_id"]
        sig_row = sigs_by_id[sig_id]
        assert sig_row["record_type"] == expected_rt
        assert nv["signature_content_hash"] == sig_row["content_hash"]
        assert nv["signature_meaning"] == sig_row["signature_meaning"]
        assert datetime.fromisoformat(nv["auth_time"]) == sig_row["auth_time"].astimezone(UTC)
        assert nv["is_demo"] is bool(sig_row["is_demo"])

    with Session(engine(fresh_database.auditor)) as s, s.begin():
        res = verify_chain(s)
        assert res.valid is True
        assert res.checked_rows >= 5


def test_0032_stamp_database_clock_resists_pg_temp_shadowing(fresh_database: Databases) -> None:
    """Migration 0032 pins search_path and pg_catalog.clock_timestamp() on stamp_database_clock."""
    with engine(fresh_database.app).begin() as c:
        c.execute(
            text(
                "CREATE FUNCTION pg_temp.clock_timestamp() RETURNS timestamptz"
                " LANGUAGE sql AS $$ SELECT '2020-01-01T00:00:00Z'::timestamptz $$"
            )
        )
        c.execute(
            text(
                "INSERT INTO principal_role_observations"
                " (subject, issuer, name, traceq_roles, other_roles_count, is_demo)"
                " VALUES ('sub-temp', 'http://127.0.0.1:9000', 'Spoof Attempt', '{}', 0, true)"
            )
        )
        stamped_at = c.execute(
            text(
                "SELECT at FROM principal_role_observations"
                " WHERE subject = 'sub-temp' ORDER BY id DESC LIMIT 1"
            )
        ).scalar_one()

    assert stamped_at.astimezone(UTC).year >= 2026


def test_worker_finish_keeps_audit_trail_chain_head_as_leaf_lock(
    fresh_database: Databases, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Worker._finish() completes lock_equipment + upload_jobs/upload_budget before audit.append."""
    from test_test_step_proposals import add_drafted_run

    from traceq import audit as audit_mod
    from traceq.uploads import worker as worker_mod

    run_id = "20261203T000001Z-lock01"
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    add_drafted_run(runs_dir, run_id)

    app_db = engine(fresh_database.app)
    worker_db = engine(fresh_database.worker)
    with transaction(app_db) as s:
        job = store.accept(
            s,
            ALICE,
            equipment="TP-201",
            rev=0,
            sha256="a" * 64,
            size_bytes=128,
            pages=2,
            estimate=Decimal("0.010000"),
            ceiling=Decimal("5.000000"),
        )
    with transaction(worker_db) as s:
        claimed = store.claim_next(s)
        assert claimed is not None and claimed.id == job.id

    events: list[str] = []
    orig_lock_equipment = worker_mod.lock_equipment
    orig_finish = store.finish
    orig_audit_append = audit_mod.append

    def spy_lock_equipment(session: Session, eq: str) -> None:
        events.append("lock_equipment")
        orig_lock_equipment(session, eq)

    def spy_finish(session: Session, *args: Any, **kwargs: Any) -> None:
        events.append("store_finish_begin")
        orig_finish(session, *args, **kwargs)
        events.append("store_finish_end")

    def spy_audit_append(
        session: Session, actor: Any, action: str, *args: Any, **kwargs: Any
    ) -> Any:
        events.append(f"audit:{action}")
        return orig_audit_append(session, actor, action, *args, **kwargs)

    monkeypatch.setattr(worker_mod, "lock_equipment", spy_lock_equipment)
    monkeypatch.setattr(store, "finish", spy_finish)
    monkeypatch.setattr(audit_mod, "append", spy_audit_append)

    w = worker_mod.Worker(
        worker_db,
        lambda *_a, **_kw: worker_mod.RunResult(run_id=run_id, live_cost_usd=0.0),
        tmp_path / "blobs",
        runs_dir,
    )
    w._finish(claimed, run_id=run_id, cost=Decimal("0"), message=None)

    first_audit_idx = next(i for i, e in enumerate(events) if e.startswith("audit:"))
    assert events.index("lock_equipment") < first_audit_idx
    assert events.index("store_finish_end") < first_audit_idx
    assert [e for e in events if e.startswith("audit:")] == [
        "audit:run imported",
        "audit:review round opened",
        "audit:draft upload succeeded",
    ]
