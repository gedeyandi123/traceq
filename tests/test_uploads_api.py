"""Browser upload of a Protocol Draft and the background worker, over HTTP with a real Postgres
and the demo issuer (spec #375, ticket S5; spec #342).

The runner is a stand-in that writes the fixture run of ``tests/test_proposals_api.py`` for
each job: what is under test is the queue, the checks, the budget, the revision numbers and
what the worker does with a run, not the pipeline (``tests/test_run.py``). Nothing here sends
an LLM call.
"""

from __future__ import annotations

import getpass
import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from conftest import Databases, DemoIssuer
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_proposals_api import add_run, bearer, token
from test_upload_checks import pdf

from traceq import audit
from traceq import db as traceq_db
from traceq.ai import MissingRecording, Recorder
from traceq.app.api import create_app
from traceq.audit import Actor
from traceq.db import draft_revisions, engine, locks, transaction
from traceq.documents import VERSIONS, CorpusDocument, Page
from traceq.documents.cache import IngestCache, Ingested
from traceq.identity import IdentitySettings
from traceq.review.draft import DRAFT_STAGE_VERSION, draft_edition, draft_requests
from traceq.uploads import RunResult, UploadSettings, Worker, store
from traceq.uploads.checks import sha256_of
from traceq.uploads.runner import RunFailed, draft_doc_id, has_draft_recording, package_runner
from traceq.uploads.store import Job
from traceq.uploads.worker import FAILURE_MESSAGES

PDF = {"content-type": "application/pdf"}
RECORDINGS = Path(__file__).resolve().parents[1] / "recordings"


class Fake:
    """The runner: one fixture run per job, or the error a test asks for."""

    def __init__(self, runs: Path) -> None:
        self.runs = runs
        self.seen: list[Job] = []
        self.error: Exception | None = None
        self.live_cost = 0.0

    def __call__(self, job: Job, path: Path) -> RunResult:
        self.seen.append(job)
        assert path.read_bytes() and sha256_of(path.read_bytes()) == job.sha256
        if self.error is not None:
            raise self.error
        run_id = f"20261127T09{job.id:02d}00Z-up{job.id:04d}"
        add_run(self.runs, run_id)
        return RunResult(run_id, self.live_cost)


def _never_called() -> Any:
    raise AssertionError("the runner of these tests never reads live")


def record_draft(settings: UploadSettings, data: bytes, pages: int, rev: int) -> None:
    """What a live read of ``data`` uploaded as revision ``rev`` leaves behind: its ingest and
    one recording per page, named by the key the run looks up (the draft stage recorder)."""
    sha = sha256_of(data)
    texts = [Page(n, f"page {n} text") for n in range(1, pages + 1)]
    IngestCache(settings.package_recordings / "ingest").put(
        Ingested(sha, VERSIONS["born_digital"], "test", tuple(texts), (0.0,) * pages, 0.0, None)
    )
    recorder = Recorder(settings.package_recordings, settings.model, DRAFT_STAGE_VERSION)
    doc = CorpusDocument(
        draft_doc_id(settings.equipment), rev, "oq_protocol", "born_digital", "id", Path(), sha
    )
    settings.package_recordings.mkdir(parents=True, exist_ok=True)
    for request in draft_requests(doc, texts, draft_edition(settings.package_version)):
        (settings.package_recordings / f"{recorder.key(request)}.json").write_text("{}")


@pytest.fixture
def runs(tmp_path: Path) -> Path:
    path = tmp_path / "runs"
    path.mkdir()
    return path


@pytest.fixture
def settings(tmp_path: Path) -> UploadSettings:
    return UploadSettings(
        equipment="TP-201",
        store=tmp_path / "uploads",
        corpus=tmp_path / "corpus",
        recordings=tmp_path / "recordings",
        package_recordings=tmp_path / "package-recordings",
        model="m",
        budget_usd=0.05,
        max_bytes=50_000,
        max_pages=3,
        estimate_per_page_usd=0.01,
        live=_never_called,
    )


@pytest.fixture
def client(
    runs: Path, settings: UploadSettings, demo_issuer: DemoIssuer, fresh_database: Databases
) -> TestClient:
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    return TestClient(
        create_app(runs, identity=identity, database=fresh_database.app, uploads=settings)
    )


@pytest.fixture
def decider(demo_issuer: DemoIssuer) -> dict[str, str]:
    return bearer(token(demo_issuer, decider=True))


@pytest.fixture
def worker(fresh_database: Databases, runs: Path, settings: UploadSettings) -> Worker:
    return Worker(engine(fresh_database.worker), Fake(runs), settings.blobs, runs)


def upload(
    client: TestClient, headers: dict[str, str], data: bytes, equipment: str = "TP-201"
) -> Any:
    return client.post(f"/equipment/{equipment}/drafts", content=data, headers={**headers, **PDF})


def ledger(dbs: Databases) -> tuple[Decimal, Decimal]:
    with transaction(engine(dbs.app)) as session:
        return store.budget(session)


# --- The flow ---------------------------------------------------------------------------


def test_an_upload_is_queued_run_by_the_worker_and_opens_its_review_round(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    fresh_database: Databases,
    settings: UploadSettings,
) -> None:
    fake = Fake(runs)
    worker = Worker(engine(fresh_database.worker), fake, settings.blobs, runs)
    first, second = pdf(1, "rev 0"), pdf(2, "rev 1")

    r = upload(client, decider, first)
    assert r.status_code == 202, r.text
    job = r.json()
    assert (job["rev"], job["status"], job["pages"]) == (0, "queued", 1)
    assert job["sha256"] == sha256_of(first)
    assert (settings.blobs / f"{job['sha256']}.pdf").read_bytes() == first
    assert list(settings.blobs.iterdir()) == [settings.blobs / f"{job['sha256']}.pdf"]

    done = worker.run_once()
    assert done is not None and done.status == "succeeded"
    polled = client.get(f"/uploads/{job['id']}", headers=decider).json()
    assert polled["status"] == "succeeded" and polled["run_id"] == done.run_id
    rounds = client.get(f"/runs/{done.run_id}/rounds", headers=decider).json()
    assert [x["round_number"] for x in rounds["rounds"]] == [1]

    assert upload(client, decider, second).json()["rev"] == 1
    again = worker.run_once()
    assert again is not None and again.run_id != done.run_id
    rounds = client.get(f"/runs/{again.run_id}/rounds", headers=decider).json()
    assert [x["round_number"] for x in rounds["rounds"]] == [1, 2]
    assert rounds["diff"] is not None

    assert worker.run_once() is None  # the queue is empty
    listed = client.get("/equipment/TP-201/drafts", headers=decider).json()
    assert [j["rev"] for j in listed["jobs"]] == [1, 0]
    assert (listed["max_bytes"], listed["max_pages"]) == (50_000, 3)
    assert "synthetic" in listed["cloud_notice"] and "external" in listed["cloud_notice"]
    assert [j.rev for j in fake.seen] == [0, 1]


def test_a_run_the_worker_imports_names_its_uploader_as_the_registrant(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    """The worker imports as the uploader, so every document version its run registers first
    names the uploader (migration 0024, ADR 0012 amended 28 November 2026)."""
    assert upload(client, decider, pdf(1, "registrant")).status_code == 202
    done = worker.run_once()
    assert done is not None and done.status == "succeeded"
    with transaction(engine(fresh_database.app)) as session:
        uploader = session.execute(
            text("SELECT subject, issuer, name FROM upload_jobs WHERE id = :id"), {"id": done.id}
        ).one()
        registrants = session.execute(
            text(
                "SELECT subject, issuer, name FROM document_versions WHERE first_seen_run_id = :run"
            ),
            {"run": done.run_id},
        ).all()
    assert registrants and {tuple(r) for r in registrants} == {tuple(uploader)}


def test_bytes_uploaded_before_for_the_equipment_are_refused_and_queue_nothing(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    data = pdf(2, "same")
    assert upload(client, decider, data).status_code == 202
    again = upload(client, decider, data)
    assert again.status_code == 409 and "already uploaded" in again.json()["detail"]
    assert worker.run_once() is not None  # finished, and still refused
    assert upload(client, decider, data).status_code == 409
    listed = client.get("/equipment/TP-201/drafts", headers=decider).json()
    assert [j["rev"] for j in listed["jobs"]] == [0]
    assert ledger(fresh_database) == (Decimal(0), Decimal(0))


def test_bytes_whose_upload_failed_may_be_uploaded_again(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    fake = Fake(runs)
    worker = Worker(engine(fresh_database.worker), fake, settings.blobs, runs)
    fake.error = MissingRecording("gone")
    data = pdf(1, "retry")
    assert upload(client, decider, data).status_code == 202
    assert worker.run_once() is not None
    again = upload(client, decider, data)
    # The failed revision was the highest: it is given again (audit C1).
    assert (again.status_code, again.json()["rev"]) == (202, 0)
    listed = client.get("/equipment/TP-201/drafts", headers=decider).json()["jobs"]
    assert [(j["rev"], j["status"]) for j in listed] == [(0, "queued"), (0, "failed")]


def test_a_failed_revision_recorded_for_replay_can_be_uploaded_again_in_replay(
    decider: dict[str, str],
    settings: UploadSettings,
    runs: Path,
    fresh_database: Databases,
    demo_issuer: DemoIssuer,
) -> None:
    """The recordings exist only for the revision the bytes were given: replay could never
    retry a failed upload if the retry got the next number (audit C1)."""
    fake = Fake(runs)
    worker = Worker(engine(fresh_database.worker), fake, settings.blobs, runs)
    data = pdf(2, "recorded, fails once")
    record_draft(settings, data, pages=2, rev=0)
    c = replay_only_client(runs, settings, fresh_database, demo_issuer)
    assert upload(c, decider, data).status_code == 202
    fake.error = OSError("the disk was full")
    assert worker.run_once() is not None
    again = upload(c, decider, data)
    assert (again.status_code, again.json()["rev"]) == (202, 0), again.text
    fake.error = None
    done = worker.run_once()
    assert done is not None and (done.rev, done.status) == (0, "succeeded")


def test_a_failed_revision_below_a_live_one_is_not_given_again(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    fake = Fake(runs)
    worker = Worker(engine(fresh_database.worker), fake, settings.blobs, runs)
    assert upload(client, decider, pdf(1, "a")).json()["rev"] == 0
    assert upload(client, decider, pdf(1, "b")).json()["rev"] == 1
    fake.error = MissingRecording("gone")
    assert worker.run_once() is not None  # rev 0 fails; rev 1 is still queued
    assert upload(client, decider, pdf(1, "c")).json()["rev"] == 2
    fake.error = None
    assert worker.run_once() is not None  # rev 1 succeeds
    fake.error = MissingRecording("gone")
    assert worker.run_once() is not None  # rev 2 fails: the highest, given again
    assert upload(client, decider, pdf(1, "d")).json()["rev"] == 2


def test_two_live_jobs_never_share_a_revision_but_a_failed_one_may(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    upload(client, decider, pdf(1, "first"))

    def queue(sha: str) -> None:
        with transaction(engine(fresh_database.app)) as session:
            store.accept(
                session,
                Actor(subject="s", issuer="i", name="Ayu"),
                equipment="TP-201",
                rev=0,
                sha256=sha * 64,
                size_bytes=1,
                pages=1,
                estimate=Decimal(0),
                ceiling=Decimal(1),
            )

    with pytest.raises(Exception, match="upload_jobs_live_rev"):
        queue("a")
    with transaction(engine(fresh_database.worker)) as session:
        session.execute(
            text(
                "UPDATE upload_jobs SET status = 'running' WHERE status = 'queued';"
                " UPDATE upload_jobs SET status = 'failed', cost_usd = 0,"
                " finished_at = clock_timestamp() WHERE status = 'running'"
            )
        )
        # the ledger equals its open jobs when the transaction ends (migration 0026)
        session.execute(text("UPDATE upload_budget SET reserved_usd = 0 WHERE id = 1"))
    queue("a")
    with pytest.raises(Exception, match="upload_jobs_live_rev"):
        queue("b")


def test_the_revision_continues_after_the_draft_revisions_the_rounds_registered(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    with transaction(engine(fresh_database.app)) as session:
        session.execute(
            text(
                "INSERT INTO imported_runs (run_id, equipment, created, model, mode,"
                " pipeline_version, prompts, documents) VALUES ('r', 'TP-201', now(), 'm',"
                " 'replay', 'p', '{}', '[]')"
            )
        )
        for rev in (0, 1, 4):
            session.execute(
                text(
                    "INSERT INTO document_versions (equipment, doc_id, rev, doc_type, source,"
                    " sha256, first_seen_run_id) VALUES ('TP-201', :doc, :rev, 'protocol_draft',"
                    " 'review_package_draft', :sha, 'r')"
                ),
                {"doc": draft_doc_id("TP-201"), "rev": rev, "sha": f"{rev:064x}"},
            )
    assert upload(client, decider, pdf(1, "after the registered")).json()["rev"] == 5
    assert upload(client, decider, pdf(1, "and one more")).json()["rev"] == 6


def replay_only_client(
    runs: Path,
    settings: UploadSettings,
    fresh_database: Databases,
    demo_issuer: DemoIssuer,
) -> TestClient:
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    replay_only = replace(settings, budget_usd=0.0, live=None)
    return TestClient(
        create_app(runs, identity=identity, database=fresh_database.app, uploads=replay_only)
    )


def test_bytes_recorded_as_the_revision_they_get_reserve_nothing_even_with_no_budget(
    decider: dict[str, str],
    settings: UploadSettings,
    runs: Path,
    fresh_database: Databases,
    demo_issuer: DemoIssuer,
) -> None:
    data = pdf(2, "recorded")
    record_draft(settings, data, pages=2, rev=0)
    c = replay_only_client(runs, settings, fresh_database, demo_issuer)
    assert upload(c, decider, data).json()["reserved_usd"] == 0
    other = upload(c, decider, pdf(2, "never read"))
    assert other.status_code == 402 and "no model recording" in other.json()["detail"]


def test_bytes_recorded_as_another_revision_are_refused_up_front_in_replay(
    client: TestClient,
    decider: dict[str, str],
    settings: UploadSettings,
    runs: Path,
    fresh_database: Databases,
    demo_issuer: DemoIssuer,
) -> None:
    """The prompt names the revision, so a recording of rev 1 does not serve an upload that
    becomes rev 0: its replay would fail (``MissingRecording``) after a 202."""
    data = pdf(2, "recorded as rev 1")
    record_draft(settings, data, pages=2, rev=1)
    c = replay_only_client(runs, settings, fresh_database, demo_issuer)
    refused = upload(c, decider, data)
    assert refused.status_code == 402 and "revision 0" in refused.json()["detail"]
    assert client.get("/equipment/TP-201/drafts", headers=decider).json()["jobs"] == []
    # With a live budget it is read live, and reserves its estimate.
    assert upload(client, decider, data).json()["reserved_usd"] == 0.02


def test_an_ingest_file_without_a_model_recording_reserves_like_a_live_run(
    client: TestClient,
    decider: dict[str, str],
    settings: UploadSettings,
    runs: Path,
    fresh_database: Databases,
    demo_issuer: DemoIssuer,
) -> None:
    data = pdf(2, "parsed only")
    record_draft(settings, data, pages=2, rev=0)
    for f in settings.package_recordings.glob("*.json"):
        f.unlink()  # the ingest stays, the model recordings go
    c = replay_only_client(runs, settings, fresh_database, demo_issuer)
    assert upload(c, decider, data).status_code == 402
    assert upload(client, decider, data).json()["reserved_usd"] == 0.02


def test_the_upload_worker_thread_does_not_block_process_exit(
    runs: Path, settings: UploadSettings, demo_issuer: DemoIssuer, fresh_database: Databases
) -> None:
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    app = create_app(
        runs,
        identity=identity,
        database=fresh_database.app,
        worker_database=fresh_database.worker,
        uploads=settings,
        run_worker=True,
    )
    with TestClient(app):
        threads = [t for t in threading.enumerate() if t.name == "upload-worker"]
        assert len(threads) == 1 and threads[0].daemon


# --- Who and what ----------------------------------------------------------------------


def test_upload_and_polling_need_the_deciding_role_and_the_equipment_in_scope(
    client: TestClient, decider: dict[str, str], demo_issuer: DemoIssuer
) -> None:
    other = bearer(token(demo_issuer, decider=False))
    data = pdf(1)
    assert client.post("/equipment/TP-201/drafts", content=data, headers=PDF).status_code == 401
    assert upload(client, other, data).status_code == 403
    assert upload(client, decider, data, "TP-999").status_code == 403
    assert client.get("/equipment/TP-999/drafts", headers=decider).status_code == 403
    job = upload(client, decider, data).json()
    assert client.get(f"/uploads/{job['id']}", headers=other).status_code == 403
    assert client.get("/equipment/TP-201/drafts", headers=other).status_code == 403
    assert client.get("/uploads/999999", headers=decider).status_code == 404
    assert client.get(f"/uploads/{job['id']}").status_code == 401


def test_uploads_answer_404_when_they_are_not_configured(
    runs: Path, demo_issuer: DemoIssuer, fresh_database: Databases, decider: dict[str, str]
) -> None:
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    c = TestClient(create_app(runs, identity=identity, database=fresh_database.app))
    assert upload(c, decider, pdf(1)).status_code == 404


@pytest.mark.parametrize(
    ("make", "status"),
    [
        (lambda: b"", 422),
        (lambda: b"<html>not a pdf</html>", 422),
        (lambda: b"%PDF-1.7\n" + b"x" * 100, 422),
        (lambda: pdf(4), 422),  # over the page cap of 3
        (lambda: pdf(1) + b"\x00" * 60_000, 413),  # over the size cap
    ],
)
def test_a_file_that_is_not_a_pdf_or_passes_a_cap_is_refused_and_queues_nothing(
    client: TestClient,
    decider: dict[str, str],
    fresh_database: Databases,
    make: Callable[[], bytes],
    status: int,
) -> None:
    r = upload(client, decider, make())
    assert r.status_code == status, r.text
    assert client.get("/equipment/TP-201/drafts", headers=decider).json()["jobs"] == []
    assert ledger(fresh_database) == (Decimal(0), Decimal(0))


def test_a_body_that_is_not_sent_as_a_pdf_is_refused(
    client: TestClient, decider: dict[str, str]
) -> None:
    r = client.post("/equipment/TP-201/drafts", content=pdf(1), headers=decider)
    assert r.status_code == 415
    form = {"file": ("draft.pdf", pdf(1), "application/pdf")}
    assert client.post("/equipment/TP-201/drafts", files=form, headers=decider).status_code == 415


def test_a_chunked_body_over_the_cap_is_refused_without_a_length(
    client: TestClient, decider: dict[str, str]
) -> None:
    def body() -> Any:
        for _ in range(20):
            yield b"%PDF-" + b"x" * 5_000

    r = client.post("/equipment/TP-201/drafts", content=body(), headers={**decider, **PDF})
    assert r.status_code == 413


# --- Budget and revision numbers --------------------------------------------------------


def test_concurrent_uploads_never_reserve_past_the_budget(
    runs: Path,
    settings: UploadSettings,
    demo_issuer: DemoIssuer,
    decider: dict[str, str],
    fresh_database: Databases,
) -> None:
    # Ceiling 0.05 and 0.01 a page: five one-page uploads fit, whatever the interleaving.
    uncapped = replace(settings, max_open_jobs_per_user=20, rate_limit_requests=20)
    files = [pdf(1, f"upload {i}") for i in range(14)]
    with (
        _make_client(runs, uncapped, demo_issuer, fresh_database) as c,
        ThreadPoolExecutor(max_workers=14) as pool,
    ):
        results = list(pool.map(lambda d: upload(c, decider, d), files))
    codes = sorted(r.status_code for r in results)
    assert codes == [202] * 5 + [402] * 9
    reserved, spent = ledger(fresh_database)
    assert (reserved, spent) == (Decimal("0.05"), Decimal(0))
    revs = sorted(r.json()["rev"] for r in results if r.status_code == 202)
    assert revs == [0, 1, 2, 3, 4]
    with transaction(engine(fresh_database.app)) as session:
        held = session.execute(text("SELECT sum(reserved_usd) FROM upload_jobs")).scalar_one()
    assert held == reserved


def test_concurrent_uploads_get_distinct_consecutive_revision_numbers(
    client: TestClient, decider: dict[str, str]
) -> None:
    data = pdf(1, "same bytes")
    assert upload(client, decider, data).status_code == 202
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: upload(client, decider, pdf(1, f"r{i}")), range(4)))
    revs = sorted(r.json()["rev"] for r in results if r.status_code == 202)
    assert revs == list(range(1, 1 + len(revs)))


def test_a_failed_job_releases_its_reservation_and_charges_a_live_one_in_full(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    fake = Fake(runs)
    worker = Worker(engine(fresh_database.worker), fake, settings.blobs, runs)
    fake.error = MissingRecording("no recording for page 1 of the draft")
    upload(client, decider, pdf(2, "will fail"))
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))
    done = worker.run_once()
    assert done is not None and done.status == "failed"
    assert done.message == FAILURE_MESSAGES[MissingRecording]
    assert ledger(fresh_database) == (Decimal(0), Decimal("0.02"))
    assert done.run_id is None


def test_a_failure_the_worker_did_not_expect_shows_only_its_kind(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    fake = Fake(runs)
    worker = Worker(engine(fresh_database.worker), fake, settings.blobs, runs)
    fake.error = RuntimeError("C:/secret/path/token=abc")
    job = upload(client, decider, pdf(1, "boom")).json()
    assert worker.run_once() is not None
    polled = client.get(f"/uploads/{job['id']}", headers=decider).json()
    assert polled["status"] == "failed"
    assert "secret" not in polled["message"] and "RuntimeError" in polled["message"]
    # The worker goes on to the next job.
    fake.error = None
    upload(client, decider, pdf(1, "after"))
    after = worker.run_once()
    assert after is not None and after.status == "succeeded"


def test_the_worker_records_the_cost_of_a_live_run_and_frees_the_rest(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    fake = Fake(runs)
    fake.live_cost = 0.0018
    worker = Worker(engine(fresh_database.worker), fake, settings.blobs, runs)
    upload(client, decider, pdf(2, "live"))
    done = worker.run_once()
    assert done is not None and done.cost_usd == Decimal("0.001800")
    assert ledger(fresh_database) == (Decimal(0), Decimal("0.0018"))
    listed = client.get("/equipment/TP-201/drafts", headers=decider).json()
    assert listed["live_remaining_usd"] == pytest.approx(0.05 - 0.0018)


# --- One serialised worker --------------------------------------------------------------


def test_only_one_worker_runs_at_a_time(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    upload(client, decider, pdf(1, "queued"))
    with engine(fresh_database.app).connect() as other:
        other.execute(
            text("SELECT pg_advisory_lock(:a, :b)"),
            {"a": store.WORKER_LOCK[0], "b": store.WORKER_LOCK[1]},
        )
        assert worker.run_once() is None  # another worker holds the lock: this one waits
        other.execute(
            text("SELECT pg_advisory_unlock(:a, :b)"),
            {"a": store.WORKER_LOCK[0], "b": store.WORKER_LOCK[1]},
        )
        other.commit()
    done = worker.run_once()
    assert done is not None and done.status == "succeeded"


def test_a_job_left_running_by_a_dead_worker_fails_and_is_charged_its_reservation(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    job = upload(client, decider, pdf(2, "orphan")).json()
    with transaction(engine(fresh_database.worker)) as session:
        assert store.claim_next(session) is not None  # taken, never finished
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))
    upload(client, decider, pdf(1, "next"))
    done = worker.run_once()
    assert done is not None and done.rev == 1 and done.status == "succeeded"
    orphan = client.get(f"/uploads/{job['id']}", headers=decider).json()
    assert orphan["status"] == "failed" and "upload it again" in orphan["message"]
    assert orphan["cost_usd"] == 0.02  # live calls may have been billed: charged in full
    assert ledger(fresh_database) == (Decimal(0), Decimal("0.02"))


def test_a_job_never_moves_backward_or_changes_what_it_holds(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    job = upload(client, decider, pdf(1, "fixed")).json()
    assert worker.run_once() is not None
    with (
        pytest.raises(Exception, match="does not move"),
        transaction(engine(fresh_database.worker)) as session,
    ):
        session.execute(
            text("UPDATE upload_jobs SET status = 'queued' WHERE id = :id"), {"id": job["id"]}
        )
    # Owner bypasses column-level RBAC so this exercises the BEFORE UPDATE trigger directly;
    # traceq_worker is already refused at the privilege layer (migration 0028).
    with (
        pytest.raises(Exception, match="does not change"),
        transaction(engine(fresh_database.owner)) as session,
    ):
        session.execute(
            text("UPDATE upload_jobs SET sha256 = repeat('a', 64) WHERE id = :id"),
            {"id": job["id"]},
        )


# --- The real runner, replayed -----------------------------------------------------------


def test_the_real_runner_replays_the_recorded_revision_and_a_wrong_revision_is_foreseen(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    tmp_path: Path,
    fresh_database: Databases,
) -> None:
    """``write_package`` -> ``run`` (replay, the recordings of the 0.2.0 package) -> import,
    with no fake runner: the check ``has_draft_recording`` agrees with what the run finds."""
    package = json.loads(
        (RECORDINGS / "TP-201-OQ-draft-0.2.0" / "manifest.json").read_text("utf-8")
    )
    rev0 = next(d for d in package["documents"] if d["rev"] == 0)
    sha = rev0["sha256"]
    real = UploadSettings(
        equipment="TP-201",
        store=tmp_path / "uploads-real",
        corpus=RECORDINGS / "corpus-0.1.1",
        recordings=RECORDINGS / "haiku-r10",
        package_recordings=RECORDINGS / "haiku-oq-draft-r8",
        model="claude-haiku-5-5",
    )
    assert has_draft_recording(real, sha, 0)
    assert not has_draft_recording(real, sha, 1)  # the revision is in the prompt
    # The recorded ingest answers the run, so the bytes themselves are never read.
    store.save_blob(real.blobs, sha, b"%PDF-1.7 placeholder, the ingest is cached")
    worker = Worker(engine(fresh_database.worker), package_runner(real, runs), real.blobs, runs)

    def queue(rev: int) -> None:
        with transaction(engine(fresh_database.app)) as session:
            store.accept(
                session,
                Actor(subject="s", issuer="i", name="Ayu"),
                equipment="TP-201",
                rev=rev,
                sha256=sha,
                size_bytes=int(rev0["bytes"]),
                pages=int(rev0["pages"]),
                estimate=Decimal(0),
                ceiling=Decimal(0),
            )

    queue(rev=0)
    done = worker.run_once()
    assert done is not None and done.status == "succeeded", done and done.message
    assert done.cost_usd == 0 and done.run_id is not None
    rounds = client.get(f"/runs/{done.run_id}/rounds", headers=decider).json()
    assert [x["round_number"] for x in rounds["rounds"]] == [1]

    queue(rev=1)  # what the old check let through as a 202
    failed = worker.run_once()
    assert failed is not None and failed.status == "failed"
    assert failed.message is not None and "not recorded" in failed.message


# --- Ledger integrity, validated settings, the worker in the Audit Trail (ticket #393) ----


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), -0.01, 1e30, 1001.0])
def test_a_budget_that_is_not_a_sane_amount_is_refused_at_startup(
    settings: UploadSettings, bad: float
) -> None:
    with pytest.raises(ValueError, match="budget_usd"):
        replace(settings, budget_usd=bad)


@pytest.mark.parametrize(
    "field", ["estimate_per_page_usd", "max_bytes", "max_pages", "job_deadline_seconds"]
)
def test_the_other_limits_of_the_settings_are_validated_too(
    settings: UploadSettings, field: str
) -> None:
    for bad in (float("nan"), -1, 0):
        with pytest.raises(ValueError, match=field):
            replace(settings, **{field: bad})


def test_a_budget_of_zero_stays_valid(settings: UploadSettings) -> None:
    assert replace(settings, budget_usd=0.0, live=None).budget_usd == 0.0


def test_the_end_of_a_job_and_its_cost_are_in_the_audit_trail_by_the_worker(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    fake = Fake(runs)
    fake.live_cost = 0.0018
    worker = Worker(engine(fresh_database.worker), fake, settings.blobs, runs)
    ok = upload(client, decider, pdf(2, "ends well")).json()
    done = worker.run_once()
    assert done is not None and done.status == "succeeded"
    fake.error = MissingRecording("no recording for page 1 of the draft")
    bad = upload(client, decider, pdf(1, "ends badly")).json()
    failed = worker.run_once()
    assert failed is not None and failed.status == "failed"

    with transaction(engine(fresh_database.app)) as session:
        ended = [
            e
            for e in audit.entries(session)
            if e.record_type == "upload_job" and e.action.startswith("draft upload ")
        ]
    by_id = {e.record_id: e for e in ended}
    good, wrong = by_id[str(ok["id"])], by_id[str(bad["id"])]
    assert good.action == "draft upload succeeded" and wrong.action == "draft upload failed"
    for entry in (good, wrong):
        assert entry.actor == store.WORKER_ACTOR  # the worker, not the uploader
    assert isinstance(good.new_value, dict) and isinstance(wrong.new_value, dict)
    assert good.new_value["cost_usd"] == "0.001800" and good.new_value["run_id"] == done.run_id
    assert wrong.new_value["cost_usd"] == "0.010000"
    assert "recording" in str(wrong.new_value["message"])


def test_an_interrupted_job_is_in_the_audit_trail_as_the_worker(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    job = upload(client, decider, pdf(2, "orphan")).json()
    with transaction(engine(fresh_database.worker)) as session:
        assert store.claim_next(session) is not None
    assert worker.run_once() is None  # no queued job left: only the interruption is recorded
    with transaction(engine(fresh_database.app)) as session:
        mine = [
            e
            for e in audit.entries(session)
            if e.record_type == "upload_job" and e.record_id == str(job["id"])
        ]
    assert [e.action for e in mine] == ["draft uploaded", "draft upload interrupted"]
    assert mine[1].actor == store.WORKER_ACTOR


def test_a_finished_job_keeps_its_run_cost_and_message(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    job = upload(client, decider, pdf(1, "final")).json()
    assert worker.run_once() is not None
    for column, value in (
        ("run_id", "'other'"),
        ("cost_usd", "5"),
        ("message", "'rewritten'"),
        ("finished_at", "now()"),
    ):
        with (
            pytest.raises(Exception, match="finished upload job"),
            transaction(engine(fresh_database.worker)) as session,
        ):
            session.execute(
                text(f"UPDATE upload_jobs SET {column} = {value} WHERE id = :id"),
                {"id": job["id"]},
            )


def test_a_job_cannot_be_marked_finished_without_its_cost_and_time(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    job = upload(client, decider, pdf(1, "half")).json()
    with transaction(engine(fresh_database.worker)) as session:
        assert store.claim_next(session) is not None
    with (
        pytest.raises(Exception, match="upload_jobs_finished_complete"),
        transaction(engine(fresh_database.worker)) as session,
    ):
        session.execute(
            text("UPDATE upload_jobs SET status = 'failed' WHERE id = :id"), {"id": job["id"]}
        )


def test_the_spent_ledger_never_goes_down_and_its_id_is_not_updatable(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    upload(client, decider, pdf(1, "spend"))
    assert worker.run_once() is not None
    with (
        pytest.raises(Exception, match="spent"),
        transaction(engine(fresh_database.worker)) as session,
    ):
        session.execute(text("UPDATE upload_budget SET spent_usd = spent_usd - 0.01 WHERE id = 1"))
    with (
        pytest.raises(Exception, match="permission denied"),
        transaction(engine(fresh_database.worker)) as session,
    ):
        session.execute(text("UPDATE upload_budget SET id = 2 WHERE id = 1"))


def test_a_job_id_beyond_the_database_range_is_a_client_error_not_a_500(
    client: TestClient, decider: dict[str, str]
) -> None:
    assert client.get(f"/uploads/{2**63}", headers=decider).status_code == 422
    assert client.get(f"/uploads/{2**63 - 1}", headers=decider).status_code == 404


def test_the_list_of_uploads_is_limited_to_the_newest(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    for n in range(3):
        upload(client, decider, pdf(1, f"v{n}"))
        assert worker.run_once() is not None
    with transaction(engine(fresh_database.app)) as session:
        assert [j.rev for j in store.for_equipment(session, "TP-201", limit=2)] == [2, 1]


def test_migration_0022_goes_down_and_up_again_with_its_guards_restored(
    fresh_database: Databases,
) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(traceq_db.__file__).parent / "migrations"))
    cfg.attributes["url"] = fresh_database.owner
    command.downgrade(cfg, "0021")
    with transaction(engine(fresh_database.owner)) as session:
        triggers = session.execute(
            text("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'upload_%'")
        ).scalars()
        assert "upload_budget_spent_only_up" not in set(triggers)
    command.upgrade(cfg, "head")
    with transaction(engine(fresh_database.owner)) as session:
        names = set(
            session.execute(
                text("SELECT tgname FROM pg_trigger WHERE tgname LIKE 'upload_%'")
            ).scalars()
        )
        assert {"upload_budget_spent_only_up", "upload_jobs_finished_immutable"} <= names


# --- Audit fixes of 28 November (spec #375, ticket #393) ----------------------------------


@pytest.mark.parametrize(
    "error",
    [
        MissingRecording("C:/srv/recordings/abc.json is not recorded"),
        FileNotFoundError("C:/srv/runs/x/manifest.json"),
        ValueError("1 validation error for Manifest\ndocuments.0.path\n  C:/srv/secret"),
        OSError("C:/srv/secret: disk full"),
    ],
)
def test_a_failed_job_shows_a_fixed_message_per_kind_never_the_error_text(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    settings: UploadSettings,
    fresh_database: Databases,
    error: Exception,
) -> None:
    """A server path or a validation dump stays in the log (audit S5)."""
    fake = Fake(runs)
    worker = Worker(engine(fresh_database.worker), fake, settings.blobs, runs)
    fake.error = error
    job = upload(client, decider, pdf(1, f"fails with {type(error).__name__}")).json()
    assert worker.run_once() is not None
    polled = client.get(f"/uploads/{job['id']}", headers=decider).json()
    assert polled["status"] == "failed"
    assert "srv" not in polled["message"] and "C:/" not in polled["message"]
    assert polled["message"] in set(FAILURE_MESSAGES.values()) or "server log" in polled["message"]


def test_the_worker_lock_has_a_namespace_of_its_own() -> None:
    """Not the namespace of the per-Equipment upload lock (an Equipment whose hash is 1 would
    hold the worker lock), nor one of the transaction lock namespaces (audit C14)."""
    ns = store.WORKER_LOCK[0]
    assert ns not in {1, 2, 3, 4, 5, 6, locks.EQUIPMENT_LOCK_NS}


def test_the_uploads_sharing_a_revision_are_listed_newest_first(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    fake = Fake(runs)
    worker = Worker(engine(fresh_database.worker), fake, settings.blobs, runs)
    fake.error = MissingRecording("gone")
    first = upload(client, decider, pdf(1, "one")).json()
    assert worker.run_once() is not None
    second = upload(client, decider, pdf(1, "two")).json()
    listed = client.get("/equipment/TP-201/drafts", headers=decider).json()["jobs"]
    assert [j["id"] for j in listed] == [second["id"], first["id"]]


def _alembic(fresh_database: Databases) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(traceq_db.__file__).parent / "migrations"))
    cfg.attributes["url"] = fresh_database.owner
    return cfg


def _upload_job_constraints(fresh_database: Databases) -> set[str]:
    with transaction(engine(fresh_database.owner)) as session:
        return set(
            session.execute(
                text(
                    "SELECT conname FROM pg_constraint WHERE conrelid = 'upload_jobs'::regclass"
                    " UNION SELECT indexname FROM pg_indexes WHERE tablename = 'upload_jobs'"
                )
            ).scalars()
        )


def test_migration_0023_goes_down_and_up_again(fresh_database: Databases) -> None:
    cfg = _alembic(fresh_database)
    names = _upload_job_constraints(fresh_database)
    assert "upload_jobs_live_rev" in names and "upload_jobs_equipment_rev_key" not in names
    command.downgrade(cfg, "0022")
    names = _upload_job_constraints(fresh_database)
    assert "upload_jobs_equipment_rev_key" in names and "upload_jobs_live_rev" not in names
    command.upgrade(cfg, "head")
    assert "upload_jobs_live_rev" in _upload_job_constraints(fresh_database)


def test_migration_0023_does_not_go_down_while_a_revision_is_shared(
    fresh_database: Databases,
) -> None:
    """Going down needs the old unique revision again: refused, and nothing is deleted."""
    with transaction(engine(fresh_database.owner)) as session:
        for sha in ("a", "b"):
            session.execute(
                text(
                    "INSERT INTO upload_jobs (equipment, rev, sha256, size_bytes, pages,"
                    " reserved_usd, subject, issuer, name) VALUES"
                    " ('TP-201', 0, :sha, 1, 1, 0, 's', 'i', 'n')"
                ),
                {"sha": sha * 64},
            )
            if sha == "a":  # a new job is always queued (0026): the first one then fails
                session.execute(
                    text(
                        "UPDATE upload_jobs SET status = 'failed', cost_usd = 0,"
                        " finished_at = now()"
                    )
                )
    with pytest.raises(Exception, match="share a revision"):
        command.downgrade(_alembic(fresh_database), "0022")
    with transaction(engine(fresh_database.owner)) as session:
        assert session.execute(text("SELECT count(*) FROM upload_jobs")).scalar_one() == 2


# --- Cancel, reaper, and what a failed job is charged (tickets #428 and #429) --------------

CANCELLER = Actor(subject="cli:ayu", issuer="traceq-cli", name="Ayu")


def _job_entries(dbs: Databases, job_id: int) -> list[audit.Entry]:
    with transaction(engine(dbs.app)) as session:
        return [
            e
            for e in audit.entries(session)
            if e.record_type == "upload_job" and e.record_id == str(job_id)
        ]


def test_cancelling_a_queued_upload_fails_it_frees_its_reservation_and_names_who_did(
    client: TestClient,
    decider: dict[str, str],
    worker: Worker,
    fresh_database: Databases,
) -> None:
    data = pdf(2, "stuck in the queue")
    job = upload(client, decider, data).json()
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))
    with transaction(engine(fresh_database.owner)) as session:
        cancelled = store.cancel(session, job["id"], CANCELLER)
    assert cancelled.status == "failed" and cancelled.cost_usd == Decimal(0)
    assert cancelled.message is not None and "cancelled" in cancelled.message
    assert ledger(fresh_database) == (Decimal(0), Decimal(0))
    assert worker.run_once() is None  # nothing is left to run

    entries = _job_entries(fresh_database, job["id"])
    assert [e.action for e in entries] == ["draft uploaded", "draft upload cancelled"]
    assert entries[1].actor == CANCELLER  # the person, not the worker
    assert isinstance(entries[1].old_value, dict) and entries[1].old_value["status"] == "queued"
    assert isinstance(entries[1].new_value, dict)
    assert entries[1].new_value["status"] == "failed"
    assert entries[1].new_value["cost_usd"] == "0.000000"

    # The bytes may be uploaded again, as the revision they were given.
    again = upload(client, decider, data)
    assert (again.status_code, again.json()["rev"]) == (202, 0)


def test_cancelling_a_running_upload_charges_its_whole_reservation(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    """Whether a live call went out is not known: charged as ``interrupted`` charges."""
    job = upload(client, decider, pdf(2, "hangs in ingest")).json()
    with transaction(engine(fresh_database.worker)) as session:
        assert store.claim_next(session) is not None
    with transaction(engine(fresh_database.owner)) as session:
        cancelled = store.cancel(session, job["id"], CANCELLER)
    assert cancelled.status == "failed" and cancelled.cost_usd == Decimal("0.02")
    assert ledger(fresh_database) == (Decimal(0), Decimal("0.02"))
    assert _job_entries(fresh_database, job["id"])[-1].actor == CANCELLER


def test_a_finished_or_unknown_upload_cannot_be_cancelled(
    client: TestClient, decider: dict[str, str], worker: Worker, fresh_database: Databases
) -> None:
    job = upload(client, decider, pdf(1, "done")).json()
    done = worker.run_once()
    assert done is not None and done.status == "succeeded"
    with (
        pytest.raises(store.NotCancellable, match="succeeded"),
        transaction(engine(fresh_database.owner)) as session,
    ):
        store.cancel(session, job["id"], CANCELLER)
    with (
        pytest.raises(store.UnknownJob),
        transaction(engine(fresh_database.owner)) as session,
    ):
        store.cancel(session, 999_999, CANCELLER)
    assert ledger(fresh_database) == (Decimal(0), Decimal(0))
    assert [e.action for e in _job_entries(fresh_database, job["id"])] == [
        "draft uploaded",
        "draft upload succeeded",
    ]


def test_a_worker_whose_job_was_cancelled_meanwhile_imports_nothing_and_goes_on(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    fake = Fake(runs)

    def cancel_then_finish(job: Job, path: Path) -> RunResult:
        with transaction(engine(fresh_database.owner)) as session:
            store.cancel(session, job.id, CANCELLER)
        return fake(job, path)

    worker = Worker(engine(fresh_database.worker), cancel_then_finish, settings.blobs, runs)
    job = upload(client, decider, pdf(2, "cancelled while it runs")).json()
    ended = worker.run_once()
    assert ended is not None and ended.status == "failed"
    assert ended.message is not None and "cancelled" in ended.message
    assert ledger(fresh_database) == (Decimal(0), Decimal("0.02"))  # charged once, not twice
    with transaction(engine(fresh_database.app)) as session:
        assert session.execute(text("SELECT count(*) FROM imported_runs")).scalar_one() == 0
    actions = [e.action for e in _job_entries(fresh_database, job["id"])]
    assert actions == ["draft uploaded", "draft upload cancelled"]
    # The worker goes on with the next upload.
    upload(client, decider, pdf(1, "next"))
    after = worker.run_once()
    assert after is not None and after.status == "failed"  # this stand-in cancels every job


def test_the_cli_cancels_an_upload_as_the_named_operator(
    client: TestClient,
    decider: dict[str, str],
    fresh_database: Databases,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from traceq.app import cli

    job = upload(client, decider, pdf(2, "cli")).json()
    url = fresh_database.owner.render_as_string(hide_password=False)
    rc = cli.main(["uploads", "cancel", str(job["id"]), "--database", url, "--by", "Ayu Operator"])
    assert rc == 0, capsys.readouterr().err
    assert f"upload {job['id']}" in capsys.readouterr().out
    polled = client.get(f"/uploads/{job['id']}", headers=decider).json()
    assert polled["status"] == "failed" and "cancelled" in polled["message"]
    assert ledger(fresh_database) == (Decimal(0), Decimal(0))
    last = _job_entries(fresh_database, job["id"])[-1]
    assert last.action == "draft upload cancelled"
    assert last.actor.name == "Ayu Operator" and last.actor.subject.startswith("cli:")
    assert isinstance(last.new_value, dict)
    operator: dict[str, str] = last.new_value["operator"]  # who ran it, besides the label ``--by``
    assert operator["db_user"] == fresh_database.owner.username
    assert operator["os_user"] == getpass.getuser()

    # A job that is already over, or that does not exist, is refused with a message.
    assert cli.main(["uploads", "cancel", str(job["id"]), "--database", url, "--by", "A"]) == 2
    assert "failed" in capsys.readouterr().err
    assert cli.main(["uploads", "cancel", "999999", "--database", url, "--by", "A"]) == 2
    assert "no upload" in capsys.readouterr().err


def _age_the_queue(dbs: Databases, *, minutes: float) -> None:
    """Makes every queued job ``minutes`` older (the owner may; ``at`` is stamped at insert)."""
    with transaction(engine(dbs.owner)) as session:
        session.execute(
            text("UPDATE upload_jobs SET at = at - make_interval(mins => :m)"), {"m": minutes}
        )


def test_the_cli_reads_the_database_from_the_environment_and_documents_its_limits(
    client: TestClient,
    decider: dict[str, str],
    fresh_database: Databases,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from traceq.app import cli

    job = upload(client, decider, pdf(2, "cancelled through the environment")).json()
    url = fresh_database.owner.render_as_string(hide_password=False)
    monkeypatch.delenv(cli.DATABASE_ENV, raising=False)
    assert cli.main(["uploads", "cancel", str(job["id"]), "--by", "Ayu"]) == 2
    assert cli.DATABASE_ENV in capsys.readouterr().err  # no URL anywhere: says where to put it
    monkeypatch.setenv(cli.DATABASE_ENV, url)
    assert cli.main(["uploads", "cancel", str(job["id"]), "--by", "Ayu"]) == 0
    assert "cancelled" in capsys.readouterr().out
    assert ledger(fresh_database) == (Decimal(0), Decimal(0))

    with pytest.raises(SystemExit):
        cli.main(["uploads", "cancel", "--help"])
    helped = " ".join(capsys.readouterr().out.split())
    assert "not a verified identity" in helped
    assert "process list" in helped
    assert "any database credential able to update upload_jobs and upload_budget" in helped.lower()


def test_a_server_without_uploads_fails_the_queued_uploads_it_would_never_run(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> None:
    queued = upload(client, decider, pdf(2, "no worker will take me")).json()
    _age_the_queue(fresh_database, minutes=11)
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    app = create_app(runs, identity=identity, database=fresh_database.app)  # no uploads
    with TestClient(app):
        pass  # the start of the server
    with transaction(engine(fresh_database.app)) as session:
        job = store.get(session, queued["id"])
    assert job is not None and job.status == "failed"
    assert job.message is not None and "not turned on" in job.message
    assert ledger(fresh_database) == (Decimal(0), Decimal(0))
    last = _job_entries(fresh_database, queued["id"])[-1]
    assert last.action == "draft upload cancelled" and last.actor == store.WORKER_ACTOR


def test_the_worker_takes_no_next_job_while_an_abandoned_run_is_alive(
    client: TestClient,
    decider: dict[str, str],
    fresh_database: Databases,
    settings: UploadSettings,
    runs: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Heavy draft reads never overlap (ticket #429 review): while the runner reports a run it
    abandoned as alive, the queue stays paused, with one log line, and goes on when it ends."""
    queued = upload(client, decider, pdf(2, "waits for the abandoned run")).json()
    alive = {"yes": True}
    asked: list[float] = []

    def idle(timeout: float) -> bool:
        asked.append(timeout)
        return not alive["yes"]

    paused = Worker(
        engine(fresh_database.worker),
        Fake(runs),
        settings.blobs,
        runs,
        idle=idle,
        abandoned_wait=0.25,
    )
    with caplog.at_level("INFO", logger="traceq.uploads"):
        assert paused.run_once() is None
        assert paused.run_once() is None
    assert asked == [0.25, 0.25]  # it waits, bounded, each time it looks
    assert client.get(f"/uploads/{queued['id']}", headers=decider).json()["status"] == "queued"
    assert [r.message for r in caplog.records if "abandoned" in r.message].count(
        "an abandoned upload run is still alive; no next upload is taken until it ends"
    ) == 1  # said once, not at every look
    alive["yes"] = False
    done = paused.run_once()
    assert done is not None and done.id == queued["id"]


def test_the_database_counts_the_seconds_since_a_job_started(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    upload(client, decider, pdf(2, "elapsed"))
    with transaction(engine(fresh_database.worker)) as session:
        waiting = store.claim_next(session)
    assert waiting is not None and 0 <= waiting.elapsed_seconds < 5
    with transaction(engine(fresh_database.owner)) as session:
        session.execute(text("UPDATE upload_jobs SET started_at = started_at - interval '100 s'"))
    with transaction(engine(fresh_database.app)) as session:
        later = store.get(session, waiting.id)
    assert later is not None and 100 <= later.elapsed_seconds < 110


def test_a_server_without_uploads_leaves_a_queued_upload_younger_than_ten_minutes_alone(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> None:
    """A server with uploads on may be about to take it: only one waiting since before
    ``REAP_AFTER`` (ten minutes) is unserved."""
    assert timedelta(minutes=10) == store.REAP_AFTER
    queued = upload(client, decider, pdf(2, "just queued")).json()
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)

    def start_without_uploads() -> None:
        with TestClient(create_app(runs, identity=identity, database=fresh_database.app)):
            pass

    start_without_uploads()
    assert client.get(f"/uploads/{queued['id']}", headers=decider).json()["status"] == "queued"
    _age_the_queue(fresh_database, minutes=9)
    start_without_uploads()
    assert client.get(f"/uploads/{queued['id']}", headers=decider).json()["status"] == "queued"
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))
    _age_the_queue(fresh_database, minutes=2)
    start_without_uploads()
    assert client.get(f"/uploads/{queued['id']}", headers=decider).json()["status"] == "failed"


def test_the_reaper_leaves_the_queue_alone_while_a_worker_holds_the_lock(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    queued = upload(client, decider, pdf(2, "a worker is busy")).json()
    _age_the_queue(fresh_database, minutes=30)
    with engine(fresh_database.app).connect() as worker_connection:
        worker_connection.execute(
            text("SELECT pg_advisory_lock(:a, :b)"),
            {"a": store.WORKER_LOCK[0], "b": store.WORKER_LOCK[1]},
        )
        with transaction(engine(fresh_database.app)) as session:
            assert store.reap_queued(session) == []
        worker_connection.execute(
            text("SELECT pg_advisory_unlock(:a, :b)"),
            {"a": store.WORKER_LOCK[0], "b": store.WORKER_LOCK[1]},
        )
        worker_connection.commit()
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))
    with transaction(engine(fresh_database.app)) as session:
        assert [j.id for j in store.reap_queued(session)] == [queued["id"]]
    assert ledger(fresh_database) == (Decimal(0), Decimal(0))


def test_the_reaper_takes_the_age_as_a_parameter(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    upload(client, decider, pdf(2, "waiting"))
    _age_the_queue(fresh_database, minutes=15)
    with transaction(engine(fresh_database.app)) as session:
        assert store.reap_queued(session, older_than=timedelta(minutes=20)) == []
    with transaction(engine(fresh_database.app)) as session:
        assert len(store.reap_queued(session, older_than=timedelta(minutes=12))) == 1


def test_a_server_with_uploads_leaves_the_queue_alone_at_start(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    queued = upload(client, decider, pdf(2, "my worker will take me")).json()
    with client:
        pass
    assert client.get(f"/uploads/{queued['id']}", headers=decider).json()["status"] == "queued"
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))


def test_a_server_without_a_database_starts_without_reaping(runs: Path) -> None:
    with TestClient(create_app(runs)):
        pass


def test_the_start_of_a_server_without_uploads_leaves_a_running_job_to_its_worker(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> None:
    """Another server of the same database may be running it right now."""
    upload(client, decider, pdf(2, "running elsewhere"))
    with transaction(engine(fresh_database.worker)) as session:
        assert store.claim_next(session) is not None
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    with TestClient(create_app(runs, identity=identity, database=fresh_database.app)):
        pass
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))


def _failing_worker(
    fresh_database: Databases, settings: UploadSettings, error: RunFailed
) -> Worker:
    def runner(job: Job, path: Path) -> RunResult:
        raise error

    return Worker(engine(fresh_database.worker), runner, settings.blobs, settings.store)


def test_a_failed_live_job_that_sent_no_batch_is_charged_nothing(
    client: TestClient,
    decider: dict[str, str],
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    worker = _failing_worker(
        fresh_database,
        settings,
        RunFailed(ValueError("the converter failed"), cost_usd=0.0, batch_sent=False),
    )
    upload(client, decider, pdf(2, "fails in the converter"))
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))
    done = worker.run_once()
    assert done is not None and done.status == "failed"
    assert done.message == FAILURE_MESSAGES[ValueError]
    assert done.cost_usd == Decimal(0)
    assert ledger(fresh_database) == (Decimal(0), Decimal(0))  # the budget is not drained


def test_a_failed_live_job_is_charged_the_cost_the_recorder_logged_when_no_batch_went_out(
    client: TestClient,
    decider: dict[str, str],
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    worker = _failing_worker(
        fresh_database,
        settings,
        RunFailed(MissingRecording("gone"), cost_usd=0.004, batch_sent=False),
    )
    job = upload(client, decider, pdf(2, "logged cost")).json()
    done = worker.run_once()
    assert done is not None and done.cost_usd == Decimal("0.004")
    assert ledger(fresh_database) == (Decimal(0), Decimal("0.004"))
    ended = _job_entries(fresh_database, job["id"])[-1]
    assert isinstance(ended.new_value, dict) and ended.new_value["cost_usd"] == "0.004000"


def test_a_failed_live_job_that_sent_a_batch_is_charged_its_whole_reservation(
    client: TestClient,
    decider: dict[str, str],
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    worker = _failing_worker(
        fresh_database,
        settings,
        RunFailed(RuntimeError("the batch failed"), cost_usd=0.0, batch_sent=True),
    )
    upload(client, decider, pdf(2, "batch in flight"))
    done = worker.run_once()
    assert done is not None and done.status == "failed"
    assert done.cost_usd == Decimal("0.02")
    assert ledger(fresh_database) == (Decimal(0), Decimal("0.02"))
    assert done.message is not None and "RuntimeError" in done.message  # the cause, not the wrapper


def test_migration_0025_lets_a_queued_job_fail_and_goes_down_and_up_again(
    fresh_database: Databases,
) -> None:
    def moves(to: str) -> bool:
        with transaction(engine(fresh_database.owner)) as session:
            session.execute(text("DELETE FROM upload_jobs"))
            session.execute(
                text(
                    "INSERT INTO upload_jobs (equipment, rev, sha256, size_bytes, pages,"
                    " reserved_usd, subject, issuer, name) VALUES ('TP-201', 0, repeat('a', 64),"
                    " 1, 1, 0, 's', 'i', 'n')"
                )
            )
        try:
            with transaction(engine(fresh_database.owner)) as session:
                session.execute(
                    text(
                        "UPDATE upload_jobs SET status = :to, cost_usd = 0,"
                        " finished_at = clock_timestamp(),"
                        " run_id = CASE WHEN :to = 'succeeded' THEN 'r' END"
                    ),
                    {"to": to},
                )
        except Exception:
            return False
        return True

    assert moves("failed")
    assert not moves("succeeded")  # a queued job still does not skip the worker
    cfg = _alembic(fresh_database)
    command.downgrade(cfg, "0024")
    assert not moves("failed")
    command.upgrade(cfg, "head")
    assert moves("failed")


# --- Truncated list, insert guard and ledger consistency (ticket #430) ---------------------


def _insert_jobs(dbs: Databases, first: int, count: int) -> None:
    """``count`` queued jobs of TP-201 from revision ``first``, holding no reservation."""
    with transaction(engine(dbs.owner)) as session:
        session.execute(
            text(
                "INSERT INTO upload_jobs (equipment, rev, sha256, size_bytes, pages,"
                " reserved_usd, subject, issuer, name)"
                " SELECT 'TP-201', g, lpad(to_hex(g), 64, '0'), 1, 1, 0, 's', 'i', 'n'"
                " FROM generate_series(CAST(:first AS integer), CAST(:last AS integer)) g"
            ),
            {"first": first, "last": first + count - 1},
        )


def test_the_list_says_when_it_holds_only_the_newest_uploads(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    _insert_jobs(fresh_database, 0, store.LIST_LIMIT)
    full = client.get("/equipment/TP-201/drafts", headers=decider).json()
    assert len(full["jobs"]) == store.LIST_LIMIT
    assert (full["total"], full["truncated"]) == (store.LIST_LIMIT, False)

    _insert_jobs(fresh_database, store.LIST_LIMIT, 3)
    cut = client.get("/equipment/TP-201/drafts", headers=decider).json()
    assert len(cut["jobs"]) == store.LIST_LIMIT
    assert (cut["total"], cut["truncated"]) == (store.LIST_LIMIT + 3, True)
    assert cut["jobs"][0]["rev"] == store.LIST_LIMIT + 2  # the newest are the ones kept


def test_the_store_counts_every_upload_of_the_equipment(fresh_database: Databases) -> None:
    _insert_jobs(fresh_database, 0, 5)
    with transaction(engine(fresh_database.app)) as session:
        assert store.count_for_equipment(session, "TP-201") == 5
        assert store.count_for_equipment(session, "OTHER") == 0
        assert len(store.for_equipment(session, "TP-201", limit=2)) == 2


def test_a_job_is_inserted_as_queued_whatever_the_insert_says(fresh_database: Databases) -> None:
    """A compromised application role cannot add a job that already succeeded, with a run, a
    cost or a message: the database queues it (migration 0026)."""
    with transaction(engine(fresh_database.app)) as session:
        row = session.execute(
            text(
                "INSERT INTO upload_jobs (equipment, rev, sha256, size_bytes, pages, status,"
                " reserved_usd, cost_usd, run_id, message, started_at, finished_at,"
                " subject, issuer, name) VALUES ('TP-201', 0, repeat('c', 64), 1, 1, 'succeeded',"
                " 0, 9.5, 'forged-run', 'forged', now(), now(), 's', 'i', 'n')"
                " RETURNING status, cost_usd, run_id, message, started_at, finished_at"
            )
        ).one()
    assert tuple(row) == ("queued", None, None, None, None, None)


def test_the_ledger_cannot_drift_from_the_open_jobs(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    """``reserved_usd`` is the sum of the reservations of the queued and running jobs, checked
    when the transaction commits (migration 0026): lowering it, or raising a job's
    reservation without it, is refused, however the application role does it."""
    assert upload(client, decider, pdf(2, "reserved")).status_code == 202
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))

    def refused(sql: str, *, role: Any = None) -> bool:
        try:
            with transaction(engine(role or fresh_database.app)) as session:
                session.execute(text(sql))
        except Exception as e:
            assert "open upload jobs" in str(e), e
            return True
        return False

    assert refused("UPDATE upload_budget SET reserved_usd = 0 WHERE id = 1")
    assert refused("UPDATE upload_budget SET reserved_usd = reserved_usd + 1 WHERE id = 1")
    assert refused(  # a job added with a reservation the ledger does not hold
        "INSERT INTO upload_jobs (equipment, rev, sha256, size_bytes, pages, reserved_usd,"
        " subject, issuer, name) VALUES ('TP-201', 9, repeat('d', 64), 1, 1, 1, 's', 'i', 'n')"
    )
    assert refused(  # a job that ends without releasing its reservation
        "UPDATE upload_jobs SET status = 'failed', cost_usd = 0, finished_at = now()",
        role=fresh_database.worker,
    )
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))


def test_the_ledger_follows_the_open_jobs_through_cancel_and_finish(
    client: TestClient,
    decider: dict[str, str],
    worker: Worker,
    fresh_database: Databases,
) -> None:
    first = upload(client, decider, pdf(1, "one")).json()
    upload(client, decider, pdf(2, "two"))
    assert ledger(fresh_database) == (Decimal("0.03"), Decimal(0))
    with transaction(engine(fresh_database.owner)) as session:
        store.cancel(session, first["id"], CANCELLER)
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))
    assert worker.run_once() is not None  # finishes the second
    assert ledger(fresh_database) == (Decimal(0), Decimal(0))
    with transaction(engine(fresh_database.app)) as session:
        assert store.reap_queued(session) == []


def test_migration_0026_goes_down_and_up_again(fresh_database: Databases) -> None:
    def triggers() -> set[str]:
        with transaction(engine(fresh_database.owner)) as session:
            return set(
                session.execute(
                    text(
                        "SELECT tgname FROM pg_trigger WHERE tgname LIKE 'upload_%'"
                        " AND NOT tgisinternal"
                    )
                ).scalars()
            )

    guards = {"upload_jobs_insert_queued", "upload_jobs_ledger_sum", "upload_budget_ledger_sum"}
    assert guards <= triggers()
    cfg = _alembic(fresh_database)
    command.downgrade(cfg, "0025")
    assert not guards & triggers()
    with transaction(engine(fresh_database.app)) as session:  # the ledger is free again
        session.execute(text("UPDATE upload_budget SET reserved_usd = 1 WHERE id = 1"))
        session.execute(text("UPDATE upload_budget SET reserved_usd = 0 WHERE id = 1"))
    command.upgrade(cfg, "head")
    assert guards <= triggers()


def test_migration_0026_is_refused_while_the_ledger_already_drifted(
    fresh_database: Databases,
) -> None:
    cfg = _alembic(fresh_database)
    command.downgrade(cfg, "0025")
    with transaction(engine(fresh_database.owner)) as session:
        session.execute(text("UPDATE upload_budget SET reserved_usd = 1 WHERE id = 1"))
    with pytest.raises(Exception, match="open upload jobs"):
        command.upgrade(cfg, "head")


def test_migration_0026_is_refused_while_the_spent_ledger_already_drifted(
    fresh_database: Databases,
) -> None:
    cfg = _alembic(fresh_database)
    command.downgrade(cfg, "0025")
    with transaction(engine(fresh_database.owner)) as session:
        session.execute(text("UPDATE upload_budget SET spent_usd = 1 WHERE id = 1"))
    with pytest.raises(Exception, match="finished upload jobs"):
        command.upgrade(cfg, "head")


def test_the_spent_ledger_is_the_cost_of_the_finished_jobs(
    client: TestClient,
    decider: dict[str, str],
    worker: Worker,
    fresh_database: Databases,
) -> None:
    """``spent_usd`` equals the sum of ``cost_usd`` over the ``succeeded`` and ``failed`` jobs,
    checked when the transaction commits (migration 0026): raising it alone, or ending a job
    without charging the ledger what the job was charged, is refused."""
    assert upload(client, decider, pdf(2, "spent")).status_code == 202

    def refused(*statements: str) -> bool:
        try:
            with transaction(engine(fresh_database.worker)) as session:
                for sql in statements:
                    session.execute(text(sql))
        except Exception as e:
            assert "finished upload jobs" in str(e), e
            return True
        return False

    assert refused("UPDATE upload_budget SET spent_usd = spent_usd + 1 WHERE id = 1")
    assert refused(  # a job ends charged 0.01 and its reservation is freed, spent is not raised
        "UPDATE upload_jobs SET status = 'running', started_at = now()",
        "UPDATE upload_jobs SET status = 'failed', cost_usd = 0.01, finished_at = now()",
        "UPDATE upload_budget SET reserved_usd = 0 WHERE id = 1",
    )
    assert ledger(fresh_database) == (Decimal("0.02"), Decimal(0))
    done = worker.run_once()  # the real flow ends the job and keeps the equality
    assert done is not None and done.cost_usd is not None
    assert ledger(fresh_database) == (Decimal(0), done.cost_usd)
    assert refused("UPDATE upload_budget SET spent_usd = spent_usd + 0.5 WHERE id = 1")


def test_a_temporary_table_cannot_stand_in_for_the_ledger_check(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    """The check names ``public.upload_jobs`` and pins its ``search_path`` (migration 0026): a
    temporary ``upload_jobs`` holding a job that is not there does not make a ledger of 5 pass."""
    assert upload(client, decider, pdf(1, "real")).status_code == 202
    with (
        pytest.raises(Exception, match="open upload jobs"),
        transaction(engine(fresh_database.app)) as session,
    ):
        session.execute(
            text("CREATE TEMP TABLE upload_jobs (LIKE public.upload_jobs INCLUDING DEFAULTS)")
        )
        session.execute(
            text(
                "INSERT INTO pg_temp.upload_jobs (id, at, equipment, rev, sha256, size_bytes,"
                " pages, status, reserved_usd, subject, issuer, name) VALUES (99, now(), 'X', 0,"
                " repeat('a', 64), 1, 1, 'queued', 5, 's', 'i', 'n')"
            )
        )
        session.execute(text("UPDATE public.upload_budget SET reserved_usd = 5 WHERE id = 1"))
    assert ledger(fresh_database) == (Decimal("0.01"), Decimal(0))


def test_migration_0026_pins_the_search_path_of_its_functions(fresh_database: Databases) -> None:
    with transaction(engine(fresh_database.owner)) as session:
        rows = session.execute(
            text(
                "SELECT proname, proconfig FROM pg_proc WHERE proname IN"
                " ('upload_ledger_equals_open_jobs', 'upload_jobs_insert_queued')"
            )
        ).all()
    assert {r[0] for r in rows} == {"upload_ledger_equals_open_jobs", "upload_jobs_insert_queued"}
    for _, config in rows:
        assert config == ["search_path=pg_catalog, public, pg_temp"]


def test_the_latest_draft_revision_counts_only_what_a_review_package_run_read_as_the_draft(
    client: TestClient,
    decider: dict[str, str],
    worker: Worker,
    settings: UploadSettings,
    fresh_database: Databases,
) -> None:
    """One filter for "the Protocol Draft" (ticket #430): the source ``review_package_draft``.
    A corpus document that only carries the type ``protocol_draft`` is not a revision of it."""
    assert upload(client, decider, pdf(1, "draft")).status_code == 202
    done = worker.run_once()
    assert done is not None and done.run_id is not None
    doc_id = draft_doc_id(settings.equipment)
    with transaction(engine(fresh_database.owner)) as session:
        for rev, source in ((3, "review_package_draft"), (7, "corpus")):
            session.execute(
                text(
                    "INSERT INTO document_versions (equipment, doc_id, rev, doc_type, source,"
                    " sha256, first_seen_run_id) VALUES ('TP-201', :doc, :rev, 'protocol_draft',"
                    " :source, repeat('e', 64), :run)"
                ),
                {"doc": doc_id, "rev": rev, "source": source, "run": done.run_id},
            )
    with transaction(engine(fresh_database.app)) as session:
        assert draft_revisions.latest_draft_revision(session, "TP-201", doc_id) == 3


def test_two_shas_on_one_revision_are_both_recorded(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    fresh_database: Databases,
) -> None:
    """Two run folders with different SHA-256 hashes at the same (equipment, doc_id, rev)
    both register in ``document_versions``, and ``latest_draft_revision`` still reports rev 0
    (audit S8, #437)."""
    from test_draft_to_protocol_api import draft_run

    run_a = "20261127T090100Z-sha001"
    run_b = "20261127T090200Z-sha002"
    sha_a = "a" * 64
    sha_b = "b" * 64
    draft_run(runs, run_a, edit_draft=lambda d: d["document"].update({"sha256": sha_a}))
    draft_run(runs, run_b, edit_draft=lambda d: d["document"].update({"sha256": sha_b}))

    assert client.post(f"/runs/{run_a}/import", headers=decider).status_code == 200
    assert client.post(f"/runs/{run_b}/import", headers=decider).status_code == 200

    with transaction(engine(fresh_database.app)) as session:
        rows = session.execute(
            text(
                "SELECT rev, sha256, first_seen_run_id FROM document_versions"
                " WHERE equipment = 'TP-201' AND source = 'review_package_draft'"
                " ORDER BY sha256"
            )
        ).all()
        assert [(r[0], r[1], r[2]) for r in rows] == [
            (0, sha_a, run_a),
            (0, sha_b, run_b),
        ]
        doc_id = session.execute(
            text(
                "SELECT DISTINCT doc_id FROM document_versions"
                " WHERE equipment = 'TP-201' AND source = 'review_package_draft'"
            )
        ).scalar_one()
        assert draft_revisions.latest_draft_revision(session, "TP-201", doc_id) == 0


# --- Per-user caps & upload route rate limit (#479) ---------------------------------------


def _make_client(
    runs: Path,
    settings: UploadSettings,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
    *,
    rate_limit_clock: Callable[[], float] | None = None,
) -> TestClient:
    from traceq.identity.http import authenticate
    from traceq.uploads.api import create_router

    if rate_limit_clock is None:
        return TestClient(
            create_app(
                runs,
                identity=IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience),
                database=fresh_database.app,
                uploads=settings,
            )
        )
    from fastapi import FastAPI

    from traceq.identity import Verifier

    verifier = Verifier(IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience))
    app = FastAPI()
    app.include_router(
        create_router(
            engine(fresh_database.app),
            authenticate(verifier),
            settings,
            rate_limit_clock=rate_limit_clock,
        )
    )
    return TestClient(app)


def _decider_headers(issuer: DemoIssuer, subject: str) -> dict[str, str]:
    from datetime import UTC, datetime

    import httpx
    import jwt

    from traceq.identity import DECIDING_ROLE

    kid = httpx.get(f"{issuer.url}/jwks").json()["keys"][0]["kid"]
    now = datetime.now(UTC)
    tok = jwt.encode(
        {
            "iss": issuer.url,
            "sub": subject,
            "aud": issuer.audience,
            "iat": now,
            "exp": now + timedelta(minutes=10),
            "name": subject.title(),
            "roles": [DECIDING_ROLE],
        },
        issuer.key,
        algorithm="RS256",
        headers={"kid": kid},
    )
    return bearer(tok)


def test_per_user_open_job_cap_blocks_third_open_upload_and_recovers(
    runs: Path,
    settings: UploadSettings,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> None:
    capped = replace(settings, max_open_jobs_per_user=2, rate_limit_requests=20)
    with _make_client(runs, capped, demo_issuer, fresh_database) as c:
        alice = _decider_headers(demo_issuer, "alice")
        bob = _decider_headers(demo_issuer, "bob")
        p1, p2, p3 = pdf(1, "j1"), pdf(1, "j2"), pdf(1, "j3")
        record_draft(capped, p3, pages=1, rev=2)

        r1 = c.post("/equipment/TP-201/drafts", headers={**alice, **PDF}, content=p1)
        r2 = c.post("/equipment/TP-201/drafts", headers={**alice, **PDF}, content=p2)
        assert r1.status_code == 202 and r2.status_code == 202

        # 3rd open upload (even replay with estimate == 0) is refused with 429 and no Retry-After
        r3 = c.post("/equipment/TP-201/drafts", headers={**alice, **PDF}, content=p3)
        assert r3.status_code == 429
        assert "retry-after" not in {k.lower() for k in r3.headers}

        # Another user is unaffected
        r_bob = c.post("/equipment/TP-201/drafts", headers={**bob, **PDF}, content=pdf(1, "bob"))
        assert r_bob.status_code == 202

        # After one of alice's jobs is cancelled, alice can upload again
        with transaction(engine(fresh_database.owner)) as session:
            store.cancel(session, r1.json()["id"], Actor("owner", "cli", "Owner"))
        record_draft(capped, p3, pages=1, rev=3)
        r3_retry = c.post("/equipment/TP-201/drafts", headers={**alice, **PDF}, content=p3)
        assert r3_retry.status_code == 202


def test_per_user_reserved_usd_cap_blocks_live_without_blocking_replay_or_other_users(
    runs: Path,
    settings: UploadSettings,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> None:
    # Global budget 0.10, per-user reserved cap 0.02, each 2-page live PDF reserves 0.02
    capped = replace(
        settings,
        budget_usd=0.10,
        max_open_jobs_per_user=10,
        max_reserved_usd_per_user=0.02,
        rate_limit_requests=20,
    )
    with _make_client(runs, capped, demo_issuer, fresh_database) as c:
        alice = _decider_headers(demo_issuer, "alice")
        bob = _decider_headers(demo_issuer, "bob")
        p1, p2, p_rep = pdf(2, "a1"), pdf(2, "a2"), pdf(1, "rep")

        assert upload(c, alice, p1).status_code == 202
        # 2nd live upload would push alice to 0.04 > 0.02 -> 402 without touching global budget
        r2 = upload(c, alice, p2)
        assert r2.status_code == 402
        with transaction(engine(fresh_database.app)) as session:
            assert store.budget(session) == (Decimal("0.020000"), Decimal("0.000000"))

        # Replay (estimate == 0) still succeeds for alice
        record_draft(capped, p_rep, pages=1, rev=1)
        assert upload(c, alice, p_rep).status_code == 202

        # Bob can still reserve from the remaining global budget
        assert upload(c, bob, pdf(2, "b1")).status_code == 202


def test_upload_route_rate_limit_returns_429_with_retry_after_and_recovers(
    runs: Path,
    settings: UploadSettings,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> None:
    now = [10.0]
    capped = replace(
        settings,
        max_open_jobs_per_user=10,
        rate_limit_requests=2,
        rate_limit_window_seconds=30.0,
    )
    with _make_client(
        runs, capped, demo_issuer, fresh_database, rate_limit_clock=lambda: now[0]
    ) as c:
        alice = _decider_headers(demo_issuer, "alice")
        bob = _decider_headers(demo_issuer, "bob")

        assert upload(c, alice, pdf(1, "r1")).status_code == 202
        now[0] = 15.0
        assert upload(c, alice, pdf(1, "r2")).status_code == 202

        # 3rd request (wrong content-type) stops at rate limiter before body check
        now[0] = 20.0
        r3 = c.post(
            "/equipment/TP-201/drafts",
            headers={**alice, "content-type": "text/plain"},
            content=b"not-a-pdf",
        )
        assert r3.status_code == 429
        assert r3.headers.get("retry-after") == "20"

        # 4th rejected request must not extend lockout
        now[0] = 25.0
        r4 = c.post(
            "/equipment/TP-201/drafts",
            headers={**alice, "content-type": "text/plain"},
            content=b"not-a-pdf",
        )
        assert r4.status_code == 429
        assert r4.headers.get("retry-after") == "15"

        # Another user is not rate-limited
        assert upload(c, bob, pdf(1, "b1")).status_code == 202

        # After first timestamp expires (t=40.1), alice can upload again
        now[0] = 40.1
        assert upload(c, alice, pdf(1, "r3")).status_code == 202


@pytest.mark.db
def test_postgres_rate_limiter_shared_across_instances_no_lockout_extension_and_cleanup(
    runs: Path,
    settings: UploadSettings,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> None:
    from fastapi import FastAPI
    from sqlalchemy import create_engine

    from traceq.identity import Verifier
    from traceq.identity.http import authenticate
    from traceq.uploads.api import create_router
    from traceq.uploads.rate_limit import PostgresRateLimiter

    now = [1000.0]
    capped = replace(
        settings,
        max_open_jobs_per_user=10,
        rate_limit_requests=2,
        rate_limit_window_seconds=30.0,
    )
    eng_a = create_engine(fresh_database.app)
    eng_b = create_engine(fresh_database.app)
    try:
        verifier = Verifier(IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience))
        principal = authenticate(verifier)
        app_a = FastAPI()
        app_a.include_router(
            create_router(eng_a, principal, capped, rate_limit_clock=lambda: now[0])
        )
        app_b = FastAPI()
        app_b.include_router(
            create_router(eng_b, principal, capped, rate_limit_clock=lambda: now[0])
        )
        alice = _decider_headers(demo_issuer, "alice")
        bob = _decider_headers(demo_issuer, "bob")

        with TestClient(app_a) as client_a, TestClient(app_b) as client_b:
            assert upload(client_a, alice, pdf(1, "inst-a-1")).status_code == 202
            now[0] = 1005.0
            assert upload(client_b, alice, pdf(1, "inst-b-2")).status_code == 202

            with engine(fresh_database.owner).connect() as conn:
                before_row = (
                    conn.execute(
                        text(
                            "SELECT hits, updated_at FROM public.upload_rate_limits"
                            " WHERE issuer = :iss AND subject = 'alice'"
                        ),
                        {"iss": demo_issuer.url},
                    )
                    .mappings()
                    .one()
                )

            # Rejected requests on either instance return 429 and do NOT mutate hits/updated_at
            now[0] = 1010.0
            r_a = upload(client_a, alice, pdf(1, "inst-a-3"))
            assert r_a.status_code == 429
            assert r_a.headers.get("retry-after") == "20"

            now[0] = 1015.0
            r_b = upload(client_b, alice, pdf(1, "inst-b-4"))
            assert r_b.status_code == 429
            assert r_b.headers.get("retry-after") == "15"

            with engine(fresh_database.owner).connect() as conn:
                after_row = (
                    conn.execute(
                        text(
                            "SELECT hits, updated_at FROM public.upload_rate_limits"
                            " WHERE issuer = :iss AND subject = 'alice'"
                        ),
                        {"iss": demo_issuer.url},
                    )
                    .mappings()
                    .one()
                )
            assert after_row["hits"] == before_row["hits"]
            assert after_row["updated_at"] == before_row["updated_at"]

            # Another user is unaffected across both instances
            assert upload(client_b, bob, pdf(1, "bob-1")).status_code == 202

            # Lockout expires at t=1030.1 (from original hit at t=1000.0)
            now[0] = 1030.1
            assert upload(client_b, alice, pdf(1, "inst-b-ok")).status_code == 202

            # Advancing > 3600s on a new user triggers bounded cleanup of stale alice/bob buckets
            now[0] = 5000.0
            charlie = _decider_headers(demo_issuer, "charlie")
            assert upload(client_a, charlie, pdf(1, "charlie-cleanup")).status_code == 202

            with engine(fresh_database.owner).connect() as conn:
                subjects = set(
                    conn.execute(
                        text("SELECT subject FROM public.upload_rate_limits WHERE issuer = :iss"),
                        {"iss": demo_issuer.url},
                    ).scalars()
                )
            assert subjects == {"charlie"}

        # Production default (clock=None -> p_now=NULL -> Postgres clock_timestamp()) works cleanly
        prod_limiter = PostgresRateLimiter(eng_a, 1, 60.0)
        assert prod_limiter.check(issuer="https://prod.example", subject="u1") is None
        retry = prod_limiter.check(issuer="https://prod.example", subject="u1")
        assert retry is not None and 1 <= retry <= 60
    finally:
        eng_a.dispose()
        eng_b.dispose()


@pytest.mark.db
def test_postgres_rate_limiter_concurrent_bursts_do_not_deadlock_or_exceed_limit(
    fresh_database: Databases,
) -> None:
    from traceq.uploads.rate_limit import PostgresRateLimiter

    limiter = PostgresRateLimiter(engine(fresh_database.app), 5, 60.0)

    def _hit(idx: int) -> int | None:
        subject = "burst-alice" if idx < 16 else "burst-bob"
        return limiter.check(issuer="https://issuer.example", subject=subject)

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(_hit, range(19)))

    alice_results = results[:16]
    bob_results = results[16:]
    assert alice_results.count(None) == 5
    alice_rejected = [r for r in alice_results if r is not None]
    assert len(alice_rejected) == 11
    assert all(isinstance(r, int) and r >= 1 for r in alice_rejected)
    assert bob_results == [None, None, None]


@pytest.mark.db
def test_postgres_rate_limiter_fails_closed_with_503_on_db_error(
    runs: Path,
    settings: UploadSettings,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> None:
    from fastapi import FastAPI
    from sqlalchemy import create_engine, event
    from sqlalchemy.exc import OperationalError

    from traceq.identity import Verifier
    from traceq.identity.http import authenticate
    from traceq.uploads.api import create_router

    failing_eng = create_engine(fresh_database.app)

    def _fail_rate_limit(_conn: object, _cursor: object, statement: str, *_rest: object) -> None:
        if "check_upload_rate_limit" in statement:
            raise OperationalError(statement, {}, RuntimeError("rate limiter DB down"))

    event.listen(failing_eng, "before_cursor_execute", _fail_rate_limit)
    try:
        verifier = Verifier(IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience))
        app = FastAPI()
        app.include_router(create_router(failing_eng, authenticate(verifier), settings))
        decider = _decider_headers(demo_issuer, "alice")

        with TestClient(app) as c:
            r_draft = upload(c, decider, pdf(1, "fail-closed"))
            assert r_draft.status_code == 503

            r_vault_doc = c.post(
                "/equipment/TP-201/vault/documents?doc_type=urs&language=id",
                content=pdf(1, "vault-fail-closed"),
                headers={**decider, **PDF},
            )
            assert r_vault_doc.status_code == 503

            r_vault_analyze = c.post("/equipment/TP-201/vault/analyze", headers=decider)
            assert r_vault_analyze.status_code == 503
    finally:
        event.remove(failing_eng, "before_cursor_execute", _fail_rate_limit)
        failing_eng.dispose()


# --- Separate worker DB role & run_id FK (#480) -------------------------------------------


def test_app_role_cannot_update_upload_jobs_or_spent_usd(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    from sqlalchemy.exc import ProgrammingError

    job_id = upload(client, decider, pdf(1, "app-role")).json()["id"]
    with pytest.raises(ProgrammingError), transaction(engine(fresh_database.app)) as session:
        session.execute(
            text("UPDATE upload_jobs SET status = 'running' WHERE id = :id"),
            {"id": job_id},
        )
    with pytest.raises(ProgrammingError), transaction(engine(fresh_database.app)) as session:
        session.execute(text("UPDATE upload_budget SET spent_usd = 1 WHERE id = 1"))


def test_reap_stale_queued_uploads_refuses_short_interval(
    client: TestClient, decider: dict[str, str], fresh_database: Databases
) -> None:
    from sqlalchemy.exc import DatabaseError

    upload(client, decider, pdf(1, "fresh"))
    with pytest.raises(DatabaseError), transaction(engine(fresh_database.app)) as session:
        store.reap_queued(session, older_than=timedelta(minutes=2))


def test_worker_role_is_least_privilege_and_run_id_fk_enforces_imported_run_and_equipment(
    client: TestClient,
    decider: dict[str, str],
    runs: Path,
    fresh_database: Databases,
) -> None:
    from sqlalchemy.exc import IntegrityError, ProgrammingError

    job_id = upload(client, decider, pdf(1, "fk-check")).json()["id"]
    with transaction(engine(fresh_database.worker)) as session:
        claimed = store.claim_next(session)
        assert claimed is not None and claimed.id == job_id

    # Worker role cannot read/write unrelated tables (decisions or signatures)
    with pytest.raises(ProgrammingError), transaction(engine(fresh_database.worker)) as session:
        session.execute(text("SELECT 1 FROM proposal_decisions LIMIT 1"))
    with pytest.raises(ProgrammingError), transaction(engine(fresh_database.worker)) as session:
        session.execute(text("SELECT 1 FROM electronic_signatures LIMIT 1"))

    # Forged run_id not in imported_runs is refused by FK
    with pytest.raises(IntegrityError), transaction(engine(fresh_database.worker)) as session:
        session.execute(
            text(
                "UPDATE upload_jobs SET status = 'succeeded', run_id = 'forged-run',"
                " cost_usd = 0, finished_at = clock_timestamp() WHERE id = :id"
            ),
            {"id": job_id},
        )

    # Real run_id belonging to a DIFFERENT equipment is refused by composite FK
    other_run = "20261127T090500Z-oth001"
    add_run(runs, other_run)
    with transaction(engine(fresh_database.owner)) as session:
        session.execute(
            text(
                "INSERT INTO imported_runs (run_id, equipment, created, model, mode,"
                " pipeline_version, prompts, documents)"
                " VALUES (:run, 'OTHER-EQ', now(), 'm', 'replay', 'p', '{}', '[]')"
            ),
            {"run": other_run},
        )
    with pytest.raises(IntegrityError), transaction(engine(fresh_database.worker)) as session:
        session.execute(
            text(
                "UPDATE upload_jobs SET status = 'succeeded', run_id = :run,"
                " cost_usd = 0, finished_at = clock_timestamp() WHERE id = :id"
            ),
            {"id": job_id, "run": other_run},
        )


def test_migration_0027_downgrade_and_upgrade_roundtrip(fresh_database: Databases) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(traceq_db.__file__).parent / "migrations"))
    cfg.attributes["url"] = fresh_database.owner
    command.downgrade(cfg, "0026")
    command.upgrade(cfg, "head")


def test_create_app_with_run_worker_requires_worker_database(
    runs: Path, settings: UploadSettings, demo_issuer: DemoIssuer, fresh_database: Databases
) -> None:
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    with pytest.raises(ValueError, match="worker_database"):
        create_app(
            runs,
            identity=identity,
            database=fresh_database.app,
            uploads=settings,
            run_worker=True,
        )


def test_worker_role_cannot_update_immutable_upload_jobs_columns(
    client: TestClient,
    decider: dict[str, str],
    fresh_database: Databases,
) -> None:
    import psycopg
    from sqlalchemy.exc import ProgrammingError

    job_id = upload(client, decider, pdf(1, "worker-cols")).json()["id"]
    with transaction(engine(fresh_database.worker)) as session:
        claimed = store.claim_next(session)
        assert claimed is not None and claimed.id == job_id

    forbidden_updates = [
        ("subject", "'forged'"),
        ("issuer", "'https://forged.example'"),
        ("name", "'Forged'"),
        ("reserved_usd", "0"),
        ("equipment", "'OTHER-EQ'"),
        ("rev", "99"),
        ("sha256", f"'{chr(97) * 64}'"),
        ("size_bytes", "1"),
        ("pages", "1"),
    ]
    for col, expr in forbidden_updates:
        with (
            pytest.raises(ProgrammingError) as exc_info,
            transaction(engine(fresh_database.worker)) as session,
        ):
            session.execute(
                text(f"UPDATE upload_jobs SET {col} = {expr} WHERE id = :id"),
                {"id": job_id},
            )
        assert isinstance(exc_info.value.orig, psycopg.errors.InsufficientPrivilege)

    with transaction(engine(fresh_database.worker)) as session:
        store.finish(session, claimed, run_id=None, cost=Decimal("0"), message="done")


def test_migration_0028_downgrade_and_upgrade_roundtrip(fresh_database: Databases) -> None:
    cfg = Config()
    cfg.set_main_option("script_location", str(Path(traceq_db.__file__).parent / "migrations"))
    cfg.attributes["url"] = fresh_database.owner
    command.downgrade(cfg, "0027")
    command.upgrade(cfg, "head")


def test_reserve_uses_shared_equipment_lock_and_saves_blob_outside_transaction(
    client: TestClient,
    decider: dict[str, str],
    settings: UploadSettings,
    fresh_database: Databases,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from traceq.db.locks import EQUIPMENT_LOCK_NS

    # 1. store.lock_equipment acquires EQUIPMENT_LOCK_NS (5), matching traceq.db.locks.
    with transaction(engine(fresh_database.app)) as s1:
        store.lock_equipment(s1, "TP-201")
        with transaction(engine(fresh_database.owner)) as s2:
            acquired = s2.execute(
                text("SELECT pg_try_advisory_xact_lock(:ns, hashtext(:eq))"),
                {"ns": EQUIPMENT_LOCK_NS, "eq": "TP-201"},
            ).scalar_one()
            assert acquired is False

    # 2. save_blob runs before the DB transaction / store.accept acquires the lock.
    events: list[str] = []
    real_save_blob = store.save_blob
    real_accept = store.accept

    def spy_save_blob(directory: Path, sha256: str, data: bytes) -> Path:
        events.append("save_blob")
        return real_save_blob(directory, sha256, data)

    def spy_accept(*args: Any, **kwargs: Any) -> store.Job:
        events.append("accept")
        # Blob must already be on disk before the DB job row is accepted.
        assert store.blob_path(settings.blobs, kwargs["sha256"]).is_file()
        return real_accept(*args, **kwargs)

    monkeypatch.setattr(store, "save_blob", spy_save_blob)
    monkeypatch.setattr(store, "accept", spy_accept)

    resp = upload(client, decider, pdf(1, "lock-and-blob"))
    assert resp.status_code == 202
    assert events == ["save_blob", "accept"]


@pytest.mark.db
def test_migration_0033_roundtrip_rbac_and_registry_indexes(fresh_database: Databases) -> None:
    from sqlalchemy.exc import ProgrammingError

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(traceq_db.__file__).parent / "migrations"))
    cfg.attributes["url"] = fresh_database.owner

    expected_registry_indexes = {
        "review_round_events_round_id_desc_idx",
        "review_rounds_equipment_round_desc_idx",
        "protocol_events_protocol_id_desc_idx",
        "assembled_protocols_equipment_id_desc_idx",
        "execution_events_execution_id_desc_idx",
        "execution_deviation_events_deviation_id_desc_idx",
        "report_exports_qual_execution_id_desc_idx",
    }

    all_expected_indexes = sorted(expected_registry_indexes | {"upload_rate_limits_updated_at_idx"})

    # Downgrade to 0032 removes table, function, and all 7 indexes cleanly.
    command.downgrade(cfg, "0032")
    with engine(fresh_database.owner).connect() as conn:
        assert (
            conn.execute(text("SELECT to_regclass('public.upload_rate_limits')")).scalar_one()
            is None
        )
        fn_exists = conn.execute(
            text(
                "SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
                " WHERE n.nspname = 'public' AND p.proname = 'check_upload_rate_limit'"
            )
        ).scalar_one()
        assert fn_exists == 0
        remaining_indexes = set(
            conn.execute(
                text(
                    "SELECT indexname FROM pg_indexes"
                    " WHERE schemaname = 'public' AND indexname = ANY(:names)"
                ),
                {"names": all_expected_indexes},
            ).scalars()
        )
        assert remaining_indexes == set()

    # Re-upgrade to head recreates everything cleanly.
    command.upgrade(cfg, "head")

    with engine(fresh_database.owner).connect() as conn:
        reloptions = conn.execute(
            text(
                "SELECT reloptions FROM pg_class WHERE oid = 'public.upload_rate_limits'::regclass"
            )
        ).scalar_one()
        assert reloptions is not None and "fillfactor=70" in reloptions

        fn = (
            conn.execute(
                text(
                    "SELECT p.prosecdef, pg_get_userbyid(p.proowner) AS owner, p.proconfig"
                    " FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
                    " WHERE n.nspname = 'public' AND p.proname = 'check_upload_rate_limit'"
                )
            )
            .mappings()
            .one()
        )
        assert fn["prosecdef"] is True
        assert fn["owner"] == "traceq_owner"
        assert fn["proconfig"] is not None
        assert any("search_path=pg_catalog, public, pg_temp" in item for item in fn["proconfig"])

        present_indexes = {
            row["indexname"]: row["indexdef"]
            for row in conn.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes"
                    " WHERE schemaname = 'public' AND indexname = ANY(:names)"
                ),
                {"names": all_expected_indexes},
            )
            .mappings()
            .all()
        }
        assert set(present_indexes) == (
            expected_registry_indexes | {"upload_rate_limits_updated_at_idx"}
        )
        assert "qualification" in present_indexes["report_exports_qual_execution_id_desc_idx"]

    # traceq_app may EXECUTE check_upload_rate_limit, but has zero direct table privileges.
    with transaction(engine(fresh_database.app)) as session:
        retry_after = session.execute(
            text("SELECT public.check_upload_rate_limit('iss', 'sub', 5, 60.0)")
        ).scalar_one()
        assert retry_after is None

    for stmt in (
        "SELECT * FROM public.upload_rate_limits",
        "INSERT INTO public.upload_rate_limits (issuer, subject, hits, updated_at)"
        " VALUES ('i', 's', '{}'::timestamptz[], clock_timestamp())",
        "UPDATE public.upload_rate_limits SET updated_at = clock_timestamp()",
        "DELETE FROM public.upload_rate_limits",
    ):
        with (
            pytest.raises(ProgrammingError, match="permission denied"),
            transaction(engine(fresh_database.app)) as session,
        ):
            session.execute(text(stmt))

    # traceq_worker and traceq_auditor have zero access to both the function and the table.
    for role_url in (fresh_database.worker, fresh_database.auditor):
        for stmt in (
            "SELECT public.check_upload_rate_limit('iss', 'sub', 5, 60.0)",
            "SELECT * FROM public.upload_rate_limits",
        ):
            with (
                pytest.raises(ProgrammingError, match="permission denied"),
                transaction(engine(role_url)) as session,
            ):
                session.execute(text(stmt))
