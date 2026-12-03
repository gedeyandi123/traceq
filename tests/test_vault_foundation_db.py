"""Database & API integration tests for Slice 1 (#509):
- Migration 0029 upgrade/downgrade/upgrade reversibility
- Append-only triggers & least-privilege grants on equipment, equipment_events, vault_documents
- upload_jobs.job_kind immutability and draft-upload query isolation
- SECURITY DEFINER cancel_queued_upload() ownership, status, budget ledger, and audit trail
- traceq.db.vault_queries helpers (Equipment metadata, SoD excluding vmp/sop, protocol lock,
  run/job staleness)
- Idempotent Equipment registration on run import (app + worker roles) and batched GET /equipment
"""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from conftest import Databases, DemoIssuer
from fastapi.testclient import TestClient
from sqlalchemy import event, text
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from test_missed_numbers_api import COMPLETENESS
from test_proposals_api import RUN_ID, add_run, bearer, configured, token
from test_protocol_approval_api import persona_token
from test_protocol_submission_api import make_ready, post_submit
from test_test_step_proposals import add_drafted_run
from test_upload_checks import pdf

from traceq.audit import Actor, entries
from traceq.db import draft_revisions, engine, transaction, vault_queries
from traceq.db.database import HERE as DB_HERE
from traceq.db.draft_revisions import Person
from traceq.uploads import RunResult, Worker, store
from traceq.uploads.checks import sha256_of
from traceq.uploads.store import Job

ALICE = Actor(subject="sub-alice", issuer="https://issuer.example", name="Alice")
BOB = Actor(subject="sub-bob", issuer="https://issuer.example", name="Bob")


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    path = tmp_path / "runs"
    path.mkdir()
    add_drafted_run(path)
    (path / RUN_ID / "completeness.json").write_text(json.dumps(COMPLETENESS), encoding="utf-8")
    return path


@pytest.fixture
def client(runs: Path, demo_issuer: DemoIssuer, fresh_database: Databases) -> TestClient:
    return TestClient(configured(runs, demo_issuer, fresh_database))


@pytest.fixture
def decider(demo_issuer: DemoIssuer) -> dict[str, str]:
    return bearer(token(demo_issuer, decider=True))


@pytest.fixture
def reader(demo_issuer: DemoIssuer) -> dict[str, str]:
    return bearer(token(demo_issuer, decider=False))


@pytest.fixture
def approver(demo_issuer: DemoIssuer) -> dict[str, str]:
    return persona_token(demo_issuer, "dewi")


@pytest.mark.db
def test_0029_migration_reversible_grants_and_append_only_constraints(
    fresh_database: Databases,
) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(DB_HERE / "migrations"))
    cfg.attributes["url"] = fresh_database.owner

    command.downgrade(cfg, "0028")
    command.upgrade(cfg, "head")

    owner_db = engine(fresh_database.owner)
    app_db = engine(fresh_database.app)
    worker_db = engine(fresh_database.worker)

    for table in ("equipment", "equipment_events", "vault_documents"):
        with transaction(owner_db) as session:
            for role in ("traceq_app", "traceq_worker"):
                privs = set(
                    session.execute(
                        text(
                            "SELECT privilege_type FROM information_schema.role_table_grants "
                            "WHERE grantee = :role AND table_name = :table"
                        ),
                        {"role": role, "table": table},
                    ).scalars()
                )
                assert privs == {"SELECT", "INSERT"}, (table, role, privs)

            public_privs = list(
                session.execute(
                    text(
                        "SELECT privilege_type FROM information_schema.role_table_grants "
                        "WHERE grantee = 'PUBLIC' AND table_name = :table"
                    ),
                    {"table": table},
                ).scalars()
            )
            assert public_privs == []

    # Insert equipment + initial event + subsequent update event as traceq_app
    with transaction(app_db) as session:
        eq_id = session.execute(
            text(
                "INSERT INTO equipment (tag, subject, issuer, name) "
                "VALUES ('AC-01', 's1', 'i1', 'Alice') RETURNING id"
            )
        ).scalar_one()
        session.execute(
            text(
                "INSERT INTO equipment_events "
                "(equipment_id, name, category, notes, reason, subject, issuer, actor_name) "
                "VALUES (:eq_id, 'Autoclave 01', 'Sterilization', 'Cleanroom B', NULL, "
                "'s1', 'i1', 'Alice')"
            ),
            {"eq_id": eq_id},
        )
        session.execute(
            text(
                "INSERT INTO vault_documents "
                "(equipment, doc_id, rev, doc_type, format, language, scope, sha256, "
                "size_bytes, pages, subject, issuer, name) "
                "VALUES ('AC-01', 'URS-AC01', 0, 'urs', 'born_digital', 'id', 'equipment', "
                "repeat('a', 64), 1024, 3, 's1', 'i1', 'Alice')"
            )
        )

    # Subsequent equipment_events without non-blank reason is refused
    with pytest.raises(DBAPIError, match=r"(?i)reason"), transaction(app_db) as session:
        session.execute(
            text(
                "INSERT INTO equipment_events "
                "(equipment_id, name, category, notes, reason, subject, issuer, actor_name) "
                "VALUES (:eq_id, 'Autoclave 01 v2', NULL, NULL, '   ', 's1', 'i1', 'Alice')"
            ),
            {"eq_id": eq_id},
        )

    # Subsequent equipment_events WITH reason succeeds
    with transaction(app_db) as session:
        session.execute(
            text(
                "INSERT INTO equipment_events "
                "(equipment_id, name, category, notes, reason, subject, issuer, actor_name) "
                "VALUES (:eq_id, 'Autoclave 01 Updated', 'Direct Impact', 'Room 204', "
                "'Added VMP category', 's2', 'i1', 'Bob')"
            ),
            {"eq_id": eq_id},
        )

    # traceq_worker can also insert into equipment, equipment_events, and vault_documents
    with transaction(worker_db) as session:
        w_eq_id = session.execute(
            text(
                "INSERT INTO equipment (tag, subject, issuer, name) "
                "VALUES ('PW-09', 'w', 'i1', 'Worker') RETURNING id"
            )
        ).scalar_one()
        session.execute(
            text(
                "INSERT INTO equipment_events "
                "(equipment_id, name, reason, subject, issuer, actor_name) "
                "VALUES (:eq_id, 'PW-09', NULL, 'w', 'i1', 'Worker')"
            ),
            {"eq_id": w_eq_id},
        )

    # Invalid tag & doc_id rejected by CHECK constraints
    with pytest.raises(IntegrityError), transaction(app_db) as session:
        session.execute(
            text(
                "INSERT INTO equipment (tag, subject, issuer, name) "
                "VALUES ('bad lowercase', 's1', 'i1', 'Alice')"
            )
        )
    with pytest.raises(IntegrityError), transaction(app_db) as session:
        session.execute(
            text(
                "INSERT INTO vault_documents "
                "(equipment, doc_id, rev, doc_type, format, language, scope, sha256, "
                "size_bytes, pages, subject, issuer, name) "
                "VALUES ('AC-01', '../bad', 0, 'urs', 'born_digital', 'id', 'equipment', "
                "repeat('b', 64), 100, 1, 's1', 'i1', 'Alice')"
            )
        )

    # Append-only: UPDATE / DELETE / TRUNCATE refused even for owner
    for stmt in (
        "UPDATE equipment SET name = 'Tampered'",
        "DELETE FROM equipment_events",
        "UPDATE vault_documents SET pages = 99",
        "DELETE FROM vault_documents",
        "TRUNCATE vault_documents",
    ):
        with pytest.raises(ProgrammingError), transaction(app_db) as session:
            session.execute(text(stmt))
        with pytest.raises(DBAPIError, match="append-only"), transaction(owner_db) as session:
            session.execute(text(stmt))


@pytest.mark.db
def test_upload_jobs_job_kind_isolation_and_forward_only_guard(
    fresh_database: Databases,
) -> None:
    app_db = engine(fresh_database.app)
    owner_db = engine(fresh_database.owner)
    sha_draft = "1" * 64
    sha_vault = "2" * 64

    with transaction(app_db) as session:
        draft_job = store.accept(
            session,
            ALICE,
            equipment="TP-201",
            rev=0,
            sha256=sha_draft,
            size_bytes=500,
            pages=2,
            estimate=store.usd(0.01),
            ceiling=store.usd(1.00),
            job_kind="draft_upload",
        )
        vault_job = store.accept(
            session,
            BOB,
            equipment="TP-201",
            rev=0,
            sha256=sha_vault,
            size_bytes=1000,
            pages=5,
            estimate=store.usd(0.02),
            ceiling=store.usd(1.00),
            job_kind="vault_analysis",
        )
        assert draft_job.job_kind == "draft_upload"
        assert vault_job.job_kind == "vault_analysis"

    # job_kind cannot be mutated even by owner
    with (
        pytest.raises(DBAPIError, match="what an upload job holds does not change"),
        transaction(owner_db) as session,
    ):
        session.execute(
            text("UPDATE upload_jobs SET job_kind = 'draft_upload' WHERE id = :id"),
            {"id": vault_job.id},
        )

    # Draft queries ignore vault_analysis jobs completely
    with transaction(app_db) as session:
        assert store.already_uploaded(session, "TP-201", sha_draft) is True
        assert store.already_uploaded(session, "TP-201", sha_vault) is False
        assert store.next_rev(session, "TP-201", None) == 1
        assert [j.id for j in store.for_equipment(session, "TP-201")] == [draft_job.id]
        assert store.count_for_equipment(session, "TP-201") == 1
        assert draft_revisions.open_upload_revision_above(session, "TP-201", -1) == 0
        assert draft_revisions.uploaders_of_bytes(session, "TP-201", sha_vault) == []
        assert draft_revisions.uploaders_of_bytes(session, "TP-201", sha_draft) == [
            Person(subject=ALICE.subject, issuer=ALICE.issuer, name=ALICE.name)
        ]


@pytest.mark.db
def test_cancel_queued_upload_security_definer_enforces_owner_status_and_releases_budget(
    fresh_database: Databases,
) -> None:
    app_db = engine(fresh_database.app)
    worker_db = engine(fresh_database.worker)

    with transaction(app_db) as session:
        j1 = store.accept(
            session,
            ALICE,
            equipment="TP-201",
            rev=0,
            sha256="a" * 64,
            size_bytes=500,
            pages=2,
            estimate=store.usd(0.03),
            ceiling=store.usd(1.00),
        )
        j2 = store.accept(
            session,
            ALICE,
            equipment="TP-201",
            rev=1,
            sha256="b" * 64,
            size_bytes=500,
            pages=1,
            estimate=store.usd(0.01),
            ceiling=store.usd(1.00),
        )
        assert store.budget(session) == (Decimal("0.040000"), Decimal("0.000000"))

    # Missing job -> UnknownJob
    with pytest.raises(store.UnknownJob), transaction(app_db) as session:
        store.cancel_queued_job(session, 999_999, ALICE)

    # Another user cannot cancel Alice's queued job -> NotJobOwner
    with pytest.raises(store.NotJobOwner), transaction(app_db) as session:
        store.cancel_queued_job(session, j1.id, BOB)

    # Alice cancels her own queued job -> failed, cost 0, budget released, audit recorded
    with transaction(app_db) as session:
        cancelled = store.cancel_queued_job(session, j1.id, ALICE)
        assert cancelled.status == "failed"
        assert cancelled.cost_usd == Decimal("0.000000")
        assert cancelled.message == "cancelled by user"
        assert cancelled.finished_at is not None
        assert store.budget(session) == (Decimal("0.010000"), Decimal("0.000000"))
        trail = [
            e
            for e in entries(session)
            if e.record_type == "upload_job" and e.record_id == str(j1.id)
        ]
        assert trail[-1].action == "upload job cancelled"
        assert trail[-1].actor == ALICE

    # Already-cancelled job cannot be cancelled again -> NotCancellable
    with pytest.raises(store.NotCancellable), transaction(app_db) as session:
        store.cancel_queued_job(session, j1.id, ALICE)

    # Once claimed by worker (status = 'running'), user cancel is refused -> NotCancellable
    with transaction(worker_db) as session:
        claimed = store.claim_next(session)
        assert claimed is not None and claimed.id == j2.id

    with pytest.raises(store.NotCancellable), transaction(app_db) as session:
        store.cancel_queued_job(session, j2.id, ALICE)


@pytest.mark.db
def test_vault_queries_sod_excludes_vmp_sop_and_checks_locks_and_staleness(
    client: TestClient,
    decider: dict[str, str],
    approver: dict[str, str],
    runs: Path,
    fresh_database: Databases,
) -> None:
    app_db = engine(fresh_database.app)

    # Import RUN_ID via API (auto-registers TP-201 in equipment)
    assert client.post(f"/runs/{RUN_ID}/import", headers=decider).status_code == 200

    with transaction(app_db) as session:
        reg = vault_queries.get_registered_equipment(session, "TP-201")
        assert reg is not None
        assert reg.tag == "TP-201"
        assert reg.name == "TP-201"
        assert vault_queries.has_blocking_protocol_for_new_run(session, "TP-201") is False
        assert vault_queries.newer_run_or_open_job_for_equipment(session, "TP-201", RUN_ID) is None

        # Seed vault_documents for documents in RUN_ID + a vmp and sop document
        run_docs = session.execute(
            text("SELECT documents FROM imported_runs WHERE run_id = :r"),
            {"r": RUN_ID},
        ).scalar_one()
        urs_doc = next(d for d in run_docs if d["doc_id"] == "URS-TP201")
        session.execute(
            text(
                "INSERT INTO vault_documents "
                "(equipment, doc_id, rev, doc_type, format, language, scope, sha256, "
                "size_bytes, pages, subject, issuer, name) VALUES "
                "('TP-201', :urs_id, :urs_rev, 'urs', 'born_digital', 'id', 'equipment', "
                ":urs_sha, 500, 2, 'sub-urs-uploader', 'https://issuer.example', 'Urs Uploader'), "
                "('TP-201', 'VMP-SITE-01', 0, 'vmp', 'born_digital', 'id', 'site', "
                "repeat('c', 64), 500, 2, 'sub-vmp-uploader', 'https://issuer.example', 'Vmp QA'), "
                "('TP-201', 'SOP-VAL-01', 0, 'sop', 'born_digital', 'id', 'site', "
                "repeat('d', 64), 500, 2, 'sub-sop-uploader', 'https://issuer.example', 'Sop QA')"
            ),
            {
                "urs_id": urs_doc["doc_id"],
                "urs_rev": urs_doc["rev"],
                "urs_sha": urs_doc["sha256"],
            },
        )
        # Also register VMP and SOP in document_versions linked to RUN_ID to ensure corpus
        # registrants of vmp/sop are excluded while non-governance registrants are included.
        session.execute(
            text(
                "INSERT INTO document_versions "
                "(equipment, doc_id, rev, doc_type, source, sha256, first_seen_run_id, "
                "subject, issuer, name) VALUES "
                "('TP-201', 'VMP-SITE-01', 0, 'vmp', 'corpus', repeat('c', 64), :r, "
                "'sub-vmp-reg', 'https://issuer.example', 'Vmp Reg'), "
                "('TP-201', 'SOP-VAL-01', 0, 'sop', 'corpus', repeat('d', 64), :r, "
                "'sub-sop-reg', 'https://issuer.example', 'Sop Reg')"
            ),
            {"r": RUN_ID},
        )

        authors = vault_queries.vault_and_corpus_authors_for_run(session, "TP-201", RUN_ID)
        author_subjects = {p.subject for p in authors}
        assert "sub-urs-uploader" in author_subjects
        assert "sub-vmp-uploader" not in author_subjects
        assert "sub-sop-uploader" not in author_subjects
        assert "sub-vmp-reg" not in author_subjects
        assert "sub-sop-reg" not in author_subjects
        # Decider who imported RUN_ID registered non-governance corpus docs of RUN_ID
        assert len(author_subjects) >= 2

    # Start draft protocol -> still NOT blocking new runs; submit -> BLOCKING; approve -> BLOCKING
    proto = client.post(f"/runs/{RUN_ID}/protocol", headers=decider).json()
    pid = proto["id"]
    with transaction(app_db) as session:
        assert vault_queries.has_blocking_protocol_for_new_run(session, "TP-201") is False

    make_ready(client, decider, proto)
    proto = client.get(f"/runs/{RUN_ID}/protocol", headers=decider).json()
    sub_resp = post_submit(client, decider, proto)
    assert sub_resp.status_code == 200
    with transaction(app_db) as session:
        assert vault_queries.has_blocking_protocol_for_new_run(session, "TP-201") is True

    # Return to draft -> no longer blocking
    assert (
        client.post(
            f"/protocols/{pid}/return",
            headers=approver,
            json={"reason": "Check newer run"},
        ).status_code
        == 200
    )
    with transaction(app_db) as session:
        assert vault_queries.has_blocking_protocol_for_new_run(session, "TP-201") is False

    # Queuing an open vault_analysis job marks RUN_ID stale until cancelled
    with transaction(app_db) as session:
        vjob = store.accept(
            session,
            ALICE,
            equipment="TP-201",
            rev=0,
            sha256="e" * 64,
            size_bytes=100,
            pages=1,
            estimate=store.usd(0),
            ceiling=store.usd(1.00),
            job_kind="vault_analysis",
        )
        stale_job = vault_queries.newer_run_or_open_job_for_equipment(session, "TP-201", RUN_ID)
        assert stale_job is not None
        assert stale_job.open_job_id == vjob.id
        assert stale_job.open_job_kind == "vault_analysis"

        store.cancel_queued_job(session, vjob.id, ALICE)
        assert vault_queries.newer_run_or_open_job_for_equipment(session, "TP-201", RUN_ID) is None

    # Importing a second run marks RUN_ID stale with newer_run_id
    second_run = "20261130T100000Z-newer1"
    add_run(runs, second_run)
    assert client.post(f"/runs/{second_run}/import", headers=decider).status_code == 200
    with transaction(app_db) as session:
        stale_run = vault_queries.newer_run_or_open_job_for_equipment(session, "TP-201", RUN_ID)
        assert stale_run is not None
        assert stale_run.newer_run_id == second_run
        assert (
            vault_queries.newer_run_or_open_job_for_equipment(session, "TP-201", second_run) is None
        )


@pytest.mark.db
def test_worker_import_autoregisters_equipment_and_list_equipment_batches_queries(
    client: TestClient,
    reader: dict[str, str],
    runs: Path,
    tmp_path: Path,
    fresh_database: Databases,
) -> None:
    app_db = engine(fresh_database.app)
    worker_db = engine(fresh_database.worker)

    # Register 8 zero-run equipment items directly in equipment + equipment_events
    with transaction(app_db) as session:
        for i in range(1, 9):
            tag = f"ZERO-{i:02d}"
            eq_id = session.execute(
                text(
                    "INSERT INTO equipment (tag, subject, issuer, name) "
                    "VALUES (:tag, 's1', 'i1', 'Alice') RETURNING id"
                ),
                {"tag": tag},
            ).scalar_one()
            session.execute(
                text(
                    "INSERT INTO equipment_events "
                    "(equipment_id, name, category, notes, reason, subject, issuer, actor_name) "
                    "VALUES (:eq_id, :name, :cat, :notes, NULL, 's1', 'i1', 'Alice')"
                ),
                {
                    "eq_id": eq_id,
                    "name": f"Zero Run Unit {i}",
                    "cat": "Direct Impact",
                    "notes": f"Line {i}",
                },
            )
            if i == 1:
                session.execute(
                    text(
                        "INSERT INTO equipment_events "
                        "(equipment_id, name, category, notes, reason, subject, issuer, "
                        "actor_name) VALUES (:eq_id, 'Renamed Unit 1', 'Critical Utility', "
                        "'Updated note', 'Corrected VMP title', 's1', 'i1', 'Alice')"
                    ),
                    {"eq_id": eq_id},
                )

    # Worker role imports a run for a brand-new equipment tag 'WK-101'
    blobs = tmp_path / "blobs"
    sample_pdf = pdf(1, "worker")
    sha = sha256_of(sample_pdf)
    store.save_blob(blobs, sha, sample_pdf)
    with transaction(app_db) as session:
        wjob = store.accept(
            session,
            ALICE,
            equipment="WK-101",
            rev=0,
            sha256=sha,
            size_bytes=len(sample_pdf),
            pages=1,
            estimate=store.usd(0),
            ceiling=store.usd(1.00),
        )

    def fake_runner(job: Job, _path: Path) -> RunResult:
        rid = "20261130T110000Z-wk0101"
        add_run(runs, rid)
        meta_path = runs / rid / "run.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        meta["corpus"]["equipment"] = job.equipment
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        return RunResult(rid, 0.0)

    worker = Worker(worker_db, fake_runner, blobs, runs)
    done_job = worker.run_once()
    assert done_job is not None and done_job.id == wjob.id
    with transaction(app_db) as session:
        finished = store.get(session, wjob.id)
        assert finished is not None and finished.status == "succeeded"
        wk_reg = vault_queries.get_registered_equipment(session, "WK-101")
        assert wk_reg is not None and wk_reg.name == "WK-101"

    # Measure SQL statement count on GET /equipment across 10+ equipment rows (no N+1!)
    statements: list[str] = []

    def _count_sql(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        if not statement.lstrip().upper().startswith(("BEGIN", "COMMIT", "ROLLBACK")):
            statements.append(statement)

    event.listen(app_db, "before_cursor_execute", _count_sql)
    try:
        resp = client.get("/equipment", headers=reader)
    finally:
        event.remove(app_db, "before_cursor_execute", _count_sql)

    assert resp.status_code == 200
    assert len(statements) <= 10, f"expected batched queries (<=10), got {len(statements)}"

    by_eq = {item["equipment"]: item for item in resp.json()}
    assert by_eq["ZERO-01"]["run_count"] == 0
    assert by_eq["ZERO-01"]["name"] == "Renamed Unit 1"
    assert by_eq["ZERO-01"]["category"] == "Critical Utility"
    assert by_eq["ZERO-01"]["notes"] == "Updated note"
    assert by_eq["ZERO-08"]["name"] == "Zero Run Unit 8"
    assert by_eq["WK-101"]["run_count"] == 1
    assert by_eq["WK-101"]["name"] == "WK-101"


@pytest.mark.db
def test_list_equipment_scale_50_equipment_constant_queries_and_parity(
    runs: Path,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> None:
    from datetime import UTC, datetime

    client = TestClient(configured(runs, demo_issuer, fresh_database))
    reader = bearer(token(demo_issuer, decider=False))
    owner_db = engine(fresh_database.owner)
    app_db = engine(fresh_database.app)

    now_iso = datetime.now(UTC).isoformat()
    sub_hash = "a" * 64
    exec_hash = "b" * 64
    snap_hash = "c" * 64
    pdf_hash = "d" * 64

    with transaction(owner_db) as session:
        for idx in range(1, 51):
            tag = f"SCALE-{idx:02d}"
            eq_id = session.execute(
                text(
                    "INSERT INTO equipment (tag, subject, issuer, name)"
                    " VALUES (:tag, 's1', 'i1', 'Alice') RETURNING id"
                ),
                {"tag": tag},
            ).scalar_one()
            session.execute(
                text(
                    "INSERT INTO equipment_events"
                    " (equipment_id, name, category, notes, reason, subject, issuer, actor_name)"
                    " VALUES"
                    " (:eq_id, :n1, 'Direct Impact', 'n1', NULL, 's1', 'i1', 'Alice'),"
                    " (:eq_id, :n2, 'Sterilization', 'n2', 'Updated name', 's1', 'i1', 'Alice')"
                ),
                {"eq_id": eq_id, "n1": f"Unit {idx}", "n2": f"Unit {idx} Final"},
            )
            session.execute(
                text(
                    "INSERT INTO vault_documents"
                    " (equipment, doc_id, rev, doc_type, format, language, scope, sha256,"
                    "  size_bytes, pages, subject, issuer, name)"
                    " VALUES"
                    " (:tag, :urs_id, 0, 'urs', 'born_digital', 'id', 'equipment',"
                    "  :sha_u, 100, 2, 's1', 'i1', 'Alice'),"
                    " (:tag, :ds_id, 0, 'datasheet', 'born_digital', 'en', 'equipment',"
                    "  :sha_d, 100, 1, 's1', 'i1', 'Alice')"
                ),
                {
                    "tag": tag,
                    "urs_id": f"URS-{tag}",
                    "ds_id": f"DS-{tag}",
                    "sha_u": f"{idx:064x}",
                    "sha_d": f"{idx + 1000:064x}",
                },
            )

            r1 = f"20261201T01{idx:02d}00Z-s1"
            r2 = f"20261201T02{idx:02d}00Z-s2"
            for rid in (r1, r2):
                session.execute(
                    text(
                        "INSERT INTO imported_runs"
                        " (run_id, equipment, created, model, mode, pipeline_version,"
                        "  prompts, documents, completeness)"
                        " VALUES (:rid, :tag, now(), 'm', 'replay', '0.2.0', '{}'::jsonb,"
                        "  '[]'::jsonb, '{\"urs\": []}'::jsonb)"
                    ),
                    {"rid": rid, "tag": tag},
                )
            rnd1 = session.execute(
                text(
                    "INSERT INTO review_rounds (equipment, round_number, run_id)"
                    " VALUES (:tag, 1, :rid) RETURNING id"
                ),
                {"tag": tag, "rid": r1},
            ).scalar_one()
            rnd2 = session.execute(
                text(
                    "INSERT INTO review_rounds (equipment, round_number, run_id, previous_round_id)"
                    " VALUES (:tag, 2, :rid, :prev) RETURNING id"
                ),
                {"tag": tag, "rid": r2, "prev": rnd1},
            ).scalar_one()
            session.execute(
                text(
                    "INSERT INTO review_round_events"
                    " (round_id, event, reason, subject, issuer, name)"
                    " VALUES"
                    " (:r1, 'opened', NULL, 's1', 'i1', 'Alice'),"
                    " (:r2, 'opened', NULL, 's1', 'i1', 'Alice'),"
                    " (:r2, 'ready_for_protocol', NULL, 's1', 'i1', 'Alice')"
                ),
                {"r1": rnd1, "r2": rnd2},
            )

            if idx <= 10:
                # Protocol 1 approved + in_progress execution (2 open devs, 1 closed),
                # PLUS newer Protocol 2 started (Draft, unexecuted).
                p1 = session.execute(
                    text(
                        "INSERT INTO assembled_protocols (equipment, run_id)"
                        " VALUES (:tag, :rid) RETURNING id"
                    ),
                    {"tag": tag, "rid": r1},
                ).scalar_one()
                session.execute(
                    text(
                        "INSERT INTO protocol_events"
                        " (protocol_id, event, reason, subject, issuer, name,"
                        "  frozen_copy, copy_hash)"
                        " VALUES"
                        " (:pid, 'started', NULL, 's1', 'i1', 'Alice', NULL, NULL)"
                    ),
                    {"pid": p1},
                )
                sub_ev_id = session.execute(
                    text(
                        "INSERT INTO protocol_events"
                        " (protocol_id, event, reason, subject, issuer, name,"
                        "  frozen_copy, copy_hash)"
                        " VALUES"
                        " (:pid, 'submitted', NULL, 's1', 'i1', 'Alice', '{}'::jsonb, :ch)"
                        " RETURNING id"
                    ),
                    {"pid": p1, "ch": sub_hash},
                ).scalar_one()
                session.execute(
                    text(
                        "INSERT INTO protocol_events"
                        " (protocol_id, event, reason, subject, issuer, name,"
                        "  frozen_copy, copy_hash)"
                        " VALUES"
                        " (:pid, 'approved', NULL, 's2', 'i1', 'Dewi', NULL, NULL)"
                    ),
                    {"pid": p1},
                )
                ex1 = session.execute(
                    text(
                        "INSERT INTO protocol_executions"
                        " (protocol_id, submission_event_id, submission_hash)"
                        " VALUES (:pid, :sev, :ch) RETURNING id"
                    ),
                    {"pid": p1, "sev": sub_ev_id, "ch": sub_hash},
                ).scalar_one()
                session.execute(
                    text(
                        "INSERT INTO execution_events"
                        " (execution_id, event, subject, issuer, name)"
                        " VALUES (:eid, 'started', 's1', 'i1', 'Alice')"
                    ),
                    {"eid": ex1},
                )
                for dev_num, ev_list in (
                    (1, ("opened",)),
                    (2, ("opened", "submitted")),
                    (3, ("opened", "closed")),
                ):
                    dev_id = session.execute(
                        text(
                            "INSERT INTO execution_deviations"
                            " (execution_id, deviation_number, requirement, cause, description,"
                            "  subject, issuer, name)"
                            " VALUES (:eid, :dnum, :req, 'manual', 'desc', 's1', 'i1', 'Alice')"
                            " RETURNING id"
                        ),
                        {"eid": ex1, "dnum": dev_num, "req": f"R-{dev_num}"},
                    ).scalar_one()
                    for dev_ev in ev_list:
                        session.execute(
                            text(
                                "INSERT INTO execution_deviation_events"
                                " (deviation_id, event, reason, subject, issuer, name)"
                                " VALUES (:did, :ev, NULL, 's1', 'i1', 'Alice')"
                            ),
                            {"did": dev_id, "ev": dev_ev},
                        )

                p2 = session.execute(
                    text(
                        "INSERT INTO assembled_protocols (equipment, run_id)"
                        " VALUES (:tag, :rid) RETURNING id"
                    ),
                    {"tag": tag, "rid": r2},
                ).scalar_one()
                session.execute(
                    text(
                        "INSERT INTO protocol_events"
                        " (protocol_id, event, reason, subject, issuer, name,"
                        "  frozen_copy, copy_hash)"
                        " VALUES"
                        " (:pid, 'started', NULL, 's1', 'i1', 'Alice', NULL, NULL)"
                    ),
                    {"pid": p2},
                )
            elif idx <= 20:
                # Approved protocol + completed execution + qualification report export.
                p1 = session.execute(
                    text(
                        "INSERT INTO assembled_protocols (equipment, run_id)"
                        " VALUES (:tag, :rid) RETURNING id"
                    ),
                    {"tag": tag, "rid": r2},
                ).scalar_one()
                session.execute(
                    text(
                        "INSERT INTO protocol_events"
                        " (protocol_id, event, reason, subject, issuer, name,"
                        "  frozen_copy, copy_hash)"
                        " VALUES (:pid, 'started', NULL, 's1', 'i1', 'Alice', NULL, NULL)"
                    ),
                    {"pid": p1},
                )
                sub_ev_id = session.execute(
                    text(
                        "INSERT INTO protocol_events"
                        " (protocol_id, event, reason, subject, issuer, name,"
                        "  frozen_copy, copy_hash)"
                        " VALUES"
                        " (:pid, 'submitted', NULL, 's1', 'i1', 'Alice', '{}'::jsonb, :ch)"
                        " RETURNING id"
                    ),
                    {"pid": p1, "ch": sub_hash},
                ).scalar_one()
                session.execute(
                    text(
                        "INSERT INTO protocol_events"
                        " (protocol_id, event, reason, subject, issuer, name,"
                        "  frozen_copy, copy_hash)"
                        " VALUES (:pid, 'approved', NULL, 's2', 'i1', 'Dewi', NULL, NULL)"
                    ),
                    {"pid": p1},
                )
                ex1 = session.execute(
                    text(
                        "INSERT INTO protocol_executions"
                        " (protocol_id, submission_event_id, submission_hash)"
                        " VALUES (:pid, :sev, :ch) RETURNING id"
                    ),
                    {"pid": p1, "sev": sub_ev_id, "ch": sub_hash},
                ).scalar_one()
                session.execute(
                    text(
                        "INSERT INTO execution_events"
                        " (execution_id, event, subject, issuer, name)"
                        " VALUES"
                        " (:eid, 'started', 's1', 'i1', 'Alice'),"
                        " (:eid, 'completed', 's1', 'i1', 'Alice')"
                    ),
                    {"eid": ex1},
                )
                snap_payload = {
                    "generated_at": now_iso,
                    "equipment": tag,
                    "run_id": r2,
                    "protocol_id": p1,
                    "execution_id": ex1,
                    "revision_number": 1,
                    "protocol_submission_hash": sub_hash,
                    "execution_copy_hash": exec_hash,
                    "completed_at": now_iso,
                    "completer_name": "Alice",
                    "approver_name": "Dewi",
                    "approver_subject": "s2",
                    "approver_issuer": "i1",
                    "approval_note": "Approved",
                    "technical_conclusion": "qualified",
                    "counts": {
                        "iq_total": 1,
                        "iq_passed": 1,
                        "iq_failed": 0,
                        "oq_total": 1,
                        "oq_passed": 1,
                        "oq_failed": 0,
                        "unsplit_total": 0,
                        "unsplit_passed": 0,
                        "unsplit_failed": 0,
                        "vendor_reference_count": 0,
                        "total_rows": 2,
                        "total_deviations": 0,
                    },
                }
                session.execute(
                    text(
                        "INSERT INTO report_exports"
                        " (round_id, execution_id, report_kind, subject, issuer, name,"
                        "  snapshot_json, snapshot_hash, pdf_sha256, template_version,"
                        "  typst_version)"
                        " VALUES"
                        " (NULL, :eid, 'qualification', 's2', 'i1', 'Dewi',"
                        "  CAST(:snap AS jsonb), :sh, :ph, '3.0.0', '0.15.2')"
                    ),
                    {
                        "eid": ex1,
                        "snap": json.dumps(snap_payload),
                        "sh": snap_hash,
                        "ph": pdf_hash,
                    },
                )
            elif idx == 21:
                # SCALE-21: older protocol+execution WITH events, plus newer eventless
                # protocol & execution rows that must NOT shadow the older rows.
                p_old = session.execute(
                    text(
                        "INSERT INTO assembled_protocols (equipment, run_id)"
                        " VALUES (:tag, :rid) RETURNING id"
                    ),
                    {"tag": tag, "rid": r1},
                ).scalar_one()
                sub_ev_id = session.execute(
                    text(
                        "INSERT INTO protocol_events"
                        " (protocol_id, event, reason, subject, issuer, name,"
                        "  frozen_copy, copy_hash)"
                        " VALUES"
                        " (:pid, 'submitted', NULL, 's1', 'i1', 'Alice', '{}'::jsonb, :ch)"
                        " RETURNING id"
                    ),
                    {"pid": p_old, "ch": sub_hash},
                ).scalar_one()
                session.execute(
                    text(
                        "INSERT INTO protocol_events"
                        " (protocol_id, event, reason, subject, issuer, name,"
                        "  frozen_copy, copy_hash)"
                        " VALUES (:pid, 'approved', NULL, 's2', 'i1', 'Dewi', NULL, NULL)"
                    ),
                    {"pid": p_old},
                )
                ex_old = session.execute(
                    text(
                        "INSERT INTO protocol_executions"
                        " (protocol_id, submission_event_id, submission_hash)"
                        " VALUES (:pid, :sev, :ch) RETURNING id"
                    ),
                    {"pid": p_old, "sev": sub_ev_id, "ch": sub_hash},
                ).scalar_one()
                session.execute(
                    text(
                        "INSERT INTO execution_events"
                        " (execution_id, event, subject, issuer, name)"
                        " VALUES (:eid, 'started', 's1', 'i1', 'Alice')"
                    ),
                    {"eid": ex_old},
                )
                # Newer eventless protocol & execution rows:
                p_empty = session.execute(
                    text(
                        "INSERT INTO assembled_protocols (equipment, run_id)"
                        " VALUES (:tag, :rid) RETURNING id"
                    ),
                    {"tag": tag, "rid": r2},
                ).scalar_one()
                session.execute(
                    text(
                        "INSERT INTO protocol_executions"
                        " (protocol_id, submission_event_id, submission_hash)"
                        " VALUES (:pid, :sev, :ch)"
                    ),
                    {"pid": p_empty, "sev": sub_ev_id, "ch": sub_hash},
                )

    # Warm up RoleObservationRecorder cache so steady-state query count excludes one-time INSERT.
    warm = client.get("/equipment", headers=reader)
    assert warm.status_code == 200

    statements: list[str] = []

    def _count_sql(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        if not statement.lstrip().upper().startswith(("BEGIN", "COMMIT", "ROLLBACK")):
            statements.append(statement)

    event.listen(app_db, "before_cursor_execute", _count_sql)
    try:
        resp = client.get("/equipment", headers=reader)
    finally:
        event.remove(app_db, "before_cursor_execute", _count_sql)

    assert resp.status_code == 200
    assert len(statements) <= 7, (
        f"expected <= 7 batched queries, got {len(statements)}: {statements}"
    )

    by_eq = {item["equipment"]: item for item in resp.json()}
    assert len(by_eq) >= 50

    for idx in range(1, 11):
        tag = f"SCALE-{idx:02d}"
        item = by_eq[tag]
        assert item["name"] == f"Unit {idx} Final"
        assert item["vault_document_count"] == 2
        assert item["has_urs"] is True
        assert item["latest_round"]["round_number"] == 2
        assert item["latest_round"]["status"] == "ready_for_protocol"
        # Newer Draft protocol from r2, while latest_execution still reports r1 with 2 open devs.
        assert item["latest_protocol"]["run_id"] == f"20261201T02{idx:02d}00Z-s2"
        assert item["latest_protocol"]["status"] == "draft"
        assert item["latest_execution"]["run_id"] == f"20261201T01{idx:02d}00Z-s1"
        assert item["latest_execution"]["status"] == "in_progress"
        assert item["latest_execution"]["open_deviations"] == 2

    for idx in range(11, 21):
        tag = f"SCALE-{idx:02d}"
        item = by_eq[tag]
        assert item["latest_protocol"]["status"] == "approved"
        assert item["latest_execution"]["status"] == "completed"
        assert item["latest_execution"]["open_deviations"] == 0
        assert item["latest_qualification_report"]["revision_number"] == 1
        assert item["latest_qualification_report"]["technical_conclusion"] == "qualified"

    s21 = by_eq["SCALE-21"]
    assert s21["latest_protocol"]["run_id"] == "20261201T012100Z-s1"
    assert s21["latest_protocol"]["status"] == "approved"
    assert s21["latest_execution"]["run_id"] == "20261201T012100Z-s1"
    assert s21["latest_execution"]["status"] == "in_progress"
