"""Integration tests for ADR 0012 30 Nov 2026 amendments (Slice 2, ticket #510):
- Protocol lock (`submitted` / `approved` Protocol blocks new `vault/analyze` and `drafts` uploads)
- Reference-run staleness (`stale_reference_run` blocks `submit` and `approve` when a newer run or
  open job exists for the Equipment)
- Extended Separation of Duties (`uploader_approves` blocks Approvers who uploaded or registered
  Equipment-specific reference documents read by the run, while allowing site-governance `vmp`/`sop`
  uploaders to approve)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import Databases, DemoIssuer
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_missed_numbers_api import COMPLETENESS
from test_proposals_api import RUN_ID, add_run, bearer, token
from test_protocol_approval_api import both_roles, persona_token, read_by
from test_protocol_submission_api import make_ready, post_submit
from test_test_step_proposals import add_drafted_run
from test_upload_checks import pdf

from traceq.app.api import create_app
from traceq.db import engine, transaction
from traceq.identity import IdentitySettings
from traceq.uploads import UploadSettings


def _born_pdf(label: str) -> bytes:
    import typst

    src = (
        "#set page(width: 400pt, height: 400pt)\n"
        f"= Document {label}\n"
        f"Requirement {label}: Pressure shall remain within 1.0 to 3.0 bar.\n"
    )
    return typst.compile(src.encode("utf-8"))


@pytest.fixture
def runs_dir(tmp_path: Path) -> Path:
    path = tmp_path / "runs"
    path.mkdir()
    add_drafted_run(path)
    (path / RUN_ID / "completeness.json").write_text(json.dumps(COMPLETENESS), encoding="utf-8")
    return path


@pytest.fixture
def settings(tmp_path: Path) -> UploadSettings:
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "manifest.json").write_text(
        json.dumps({"version": "0.2.0", "equipment": ["TP-201"], "documents": []}),
        encoding="utf-8",
    )
    return UploadSettings(
        store=tmp_path / "uploads",
        corpus=corpus,
        recordings=tmp_path / "recordings",
        package_recordings=tmp_path / "package-recordings",
        model="claude-haiku-5-5",
        equipment=None,
        budget_usd=1.0,
        max_reserved_usd_per_user=1.0,
        live=lambda: (_ for _ in ()).throw(AssertionError("no live call expected")),
    )


@pytest.fixture
def client(
    runs_dir: Path,
    settings: UploadSettings,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
) -> TestClient:
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    return TestClient(
        create_app(
            runs_dir,
            settings.corpus,
            identity=identity,
            database=fresh_database.app,
            uploads=settings,
        )
    )


@pytest.fixture
def decider(demo_issuer: DemoIssuer) -> dict[str, str]:
    return bearer(token(demo_issuer, decider=True))


@pytest.fixture
def approver(demo_issuer: DemoIssuer) -> dict[str, str]:
    return persona_token(demo_issuer, "dewi")


@pytest.mark.db
def test_protocol_lock_blocks_vault_analyze_and_draft_uploads_while_submitted_or_approved(
    client: TestClient,
    demo_issuer: DemoIssuer,
    decider: dict[str, str],
    approver: dict[str, str],
) -> None:
    assert client.post(f"/runs/{RUN_ID}/import", headers=decider).status_code == 200
    assert (
        client.post(
            "/equipment/TP-201/vault/documents?doc_type=urs&language=id&doc_id=URS-TP201",
            content=_born_pdf("URS"),
            headers={**decider, "content-type": "application/pdf"},
        ).status_code
        == 201
    )

    proto = client.post(f"/runs/{RUN_ID}/protocol", headers=decider).json()
    make_ready(client, decider, proto)
    sub = post_submit(client, decider, proto)
    assert sub.status_code == 200, sub.text

    # Submitted Protocol locks both vault/analyze and drafts upload (409)
    vault_view = client.get("/equipment/TP-201/vault", headers=decider).json()
    assert vault_view["protocol_locked"] is True

    r_an = client.post("/equipment/TP-201/vault/analyze", headers=decider)
    assert r_an.status_code == 409

    r_dr = client.post(
        "/equipment/TP-201/drafts",
        content=pdf(1, "locked-draft"),
        headers={**decider, "content-type": "application/pdf"},
    )
    assert r_dr.status_code == 409

    # Return to Draft unlocks new runs
    assert (
        client.post(
            f"/protocols/{proto['id']}/return",
            headers=approver,
            json={"reason": "Allow re-analysis"},
        ).status_code
        == 200
    )
    assert client.get("/equipment/TP-201/vault", headers=decider).json()["protocol_locked"] is False

    # Re-submit and approve -> locked again while Approved
    decider2 = bearer(token(demo_issuer, decider=True))
    sub2 = post_submit(client, decider2, proto)
    assert sub2.status_code == 200, sub2.text
    app_res = client.post(
        f"/protocols/{proto['id']}/approve",
        headers=approver,
        json=read_by(sub2.json()),
    )
    assert app_res.status_code == 200
    assert client.post("/equipment/TP-201/vault/analyze", headers=decider).status_code == 409
    assert (
        client.post(
            "/equipment/TP-201/drafts",
            content=pdf(1, "locked-draft-2"),
            headers={**decider, "content-type": "application/pdf"},
        ).status_code
        == 409
    )


@pytest.mark.db
def test_stale_reference_run_blocks_submit_and_approve_on_open_job_or_newer_run(
    client: TestClient,
    runs_dir: Path,
    decider: dict[str, str],
    approver: dict[str, str],
) -> None:
    assert client.post(f"/runs/{RUN_ID}/import", headers=decider).status_code == 200
    assert (
        client.post(
            "/equipment/TP-201/vault/documents?doc_type=urs&language=id&doc_id=URS-TP201",
            content=_born_pdf("URS"),
            headers={**decider, "content-type": "application/pdf"},
        ).status_code
        == 201
    )

    proto = client.post(f"/runs/{RUN_ID}/protocol", headers=decider).json()
    make_ready(client, decider, proto)

    # Queue an analysis job while Protocol is in Draft -> submit refused (409 stale_reference_run)
    q_job = client.post("/equipment/TP-201/vault/analyze", headers=decider)
    assert q_job.status_code == 202
    job_id = q_job.json()["id"]

    refused_sub = post_submit(client, decider, proto)
    assert refused_sub.status_code == 409
    assert refused_sub.headers.get("X-TraceQ-Conflict") == "stale_reference_run"

    # Cancel the queued job -> submit now succeeds!
    assert client.post(f"/uploads/{job_id}/cancel", headers=decider).status_code == 200
    sub_ok = post_submit(client, decider, proto)
    assert sub_ok.status_code == 200, sub_ok.text

    # Import a newer run while Protocol is Submitted -> approve refused (409 stale_reference_run)
    newer_run = "20261130T150000Z-newer2"
    add_run(runs_dir, newer_run)
    add_drafted_run(runs_dir, newer_run)
    (runs_dir / newer_run / "completeness.json").write_text(
        json.dumps(COMPLETENESS), encoding="utf-8"
    )
    assert client.post(f"/runs/{newer_run}/import", headers=decider).status_code == 200

    refused_app = client.post(
        f"/protocols/{proto['id']}/approve",
        headers=approver,
        json=read_by(sub_ok.json()),
    )
    assert refused_app.status_code == 409
    assert refused_app.headers.get("X-TraceQ-Conflict") == "stale_reference_run"

    # Return to Draft -> still refused on submit -> withdraw and start from newer_run!
    assert (
        client.post(
            f"/protocols/{proto['id']}/return",
            headers=approver,
            json={"reason": "Newer run imported"},
        ).status_code
        == 200
    )
    assert post_submit(client, decider, proto).status_code == 409
    assert (
        client.post(
            f"/protocols/{proto['id']}/withdraw",
            headers=decider,
            json={"reason": "Restart on newer run"},
        ).status_code
        == 200
    )
    proto2 = client.post(f"/runs/{newer_run}/protocol", headers=decider)
    assert proto2.status_code == 201


@pytest.mark.db
def test_vault_sod_blocks_reference_doc_uploader_but_allows_vmp_sop_governance_uploader(
    client: TestClient,
    demo_issuer: DemoIssuer,
    decider: dict[str, str],
    approver: dict[str, str],
    fresh_database: Databases,
) -> None:
    urs_uploader = both_roles(demo_issuer, "sub-urs-author", "Rina URS Author")
    vmp_uploader = both_roles(demo_issuer, "sub-vmp-qa", "Hendra QA Governance")

    # Import RUN_ID as decider (Ayu)
    assert client.post(f"/runs/{RUN_ID}/import", headers=decider).status_code == 200

    # Insert vault_documents matching RUN_ID's URS (by Rina) + VMP & SOP (by Hendra)
    with transaction(engine(fresh_database.app)) as session:
        run_docs: list[dict[str, Any]] = session.execute(
            text("SELECT documents FROM imported_runs WHERE run_id = :r"), {"r": RUN_ID}
        ).scalar_one()
        urs_doc = next(d for d in run_docs if d["doc_id"] == "URS-TP201")
        vmp_sha = "e" * 64
        sop_sha = "f" * 64
        session.execute(
            text(
                "INSERT INTO vault_documents "
                "(equipment, doc_id, rev, doc_type, format, language, scope, sha256, "
                "size_bytes, pages, subject, issuer, name) VALUES "
                "('TP-201', :u_id, :u_rev, 'urs', 'born_digital', 'id', 'equipment', :u_sha, "
                "1024, 2, 'sub-urs-author', :iss, 'Rina URS Author'), "
                "('TP-201', 'VMP-001', 0, 'vmp', 'born_digital', 'id', 'site', :v_sha, "
                "1024, 2, 'sub-vmp-qa', :iss, 'Hendra QA Governance'), "
                "('TP-201', 'SOP-001', 0, 'sop', 'born_digital', 'id', 'site', :s_sha, "
                "1024, 1, 'sub-vmp-qa', :iss, 'Hendra QA Governance')"
            ),
            {
                "u_id": urs_doc["doc_id"],
                "u_rev": urs_doc["rev"],
                "u_sha": urs_doc["sha256"],
                "v_sha": vmp_sha,
                "s_sha": sop_sha,
                "iss": demo_issuer.url,
            },
        )
        # Include VMP-001 and SOP-001 in imported_runs.documents (via owner trigger toggle)
        # so the run read them too!
    with transaction(engine(fresh_database.owner)) as owner_s:
        owner_s.execute(text("ALTER TABLE imported_runs DISABLE TRIGGER USER"))
        updated_docs = [
            *run_docs,
            {"doc_id": "VMP-001", "rev": 0, "type": "vmp", "sha256": "e" * 64},
            {"doc_id": "SOP-001", "rev": 0, "type": "sop", "sha256": "f" * 64},
        ]
        owner_s.execute(
            text("UPDATE imported_runs SET documents = CAST(:docs AS jsonb) WHERE run_id = :r"),
            {"docs": json.dumps(updated_docs), "r": RUN_ID},
        )
        owner_s.execute(text("ALTER TABLE imported_runs ENABLE TRIGGER USER"))

    proto = client.post(f"/runs/{RUN_ID}/protocol", headers=decider).json()
    make_ready(client, decider, proto)
    sub = post_submit(client, decider, proto)
    assert sub.status_code == 200, sub.text
    body = read_by(sub.json())

    # 1. Rina (uploaded URS-TP201 in Vault) is REFUSED with 409 uploader_approves!
    r_rina = client.post(f"/protocols/{proto['id']}/approve", headers=urs_uploader, json=body)
    assert r_rina.status_code == 409, r_rina.text
    assert r_rina.headers.get("X-TraceQ-Conflict") == "uploader_approves"

    # 2. Hendra (ONLY uploaded site-governance VMP & SOP) IS ALLOWED to approve!
    r_hendra = client.post(f"/protocols/{proto['id']}/approve", headers=vmp_uploader, json=body)
    assert r_hendra.status_code == 200, r_hendra.text
    assert r_hendra.json()["status"] == "approved"


@pytest.mark.db
def test_lowercase_equipment_tag_in_drafts_resolves_canonically_and_hits_409_lock(
    client: TestClient,
    decider: dict[str, str],
) -> None:
    assert client.post(f"/runs/{RUN_ID}/import", headers=decider).status_code == 200
    proto = client.post(f"/runs/{RUN_ID}/protocol", headers=decider).json()
    make_ready(client, decider, proto)
    sub = post_submit(client, decider, proto)
    assert sub.status_code == 200, sub.text

    # Unknown equipment returns 404
    r_unknown = client.post(
        "/equipment/TP-999/drafts",
        content=pdf(1, "unknown-eq"),
        headers={**decider, "content-type": "application/pdf"},
    )
    assert r_unknown.status_code == 404

    # Lowercase registered tag resolves canonically to TP-201 and still hits 409 lock
    r_lower_list = client.get("/equipment/tp-201/drafts", headers=decider)
    assert r_lower_list.status_code == 200
    assert r_lower_list.json()["equipment"] == "TP-201"

    r_lower_upload = client.post(
        "/equipment/tp-201/drafts",
        content=pdf(1, "lower-locked-draft"),
        headers={**decider, "content-type": "application/pdf"},
    )
    assert r_lower_upload.status_code == 409


@pytest.mark.db
def test_start_protocol_on_stale_reference_run_refused_early(
    client: TestClient,
    runs_dir: Path,
    decider: dict[str, str],
) -> None:
    """O6.2: Starting a Protocol on a run superseded by a newer imported run returns 409."""
    assert client.post(f"/runs/{RUN_ID}/import", headers=decider).status_code == 200
    newer_run = "20261130T160000Z-newer3"
    add_run(runs_dir, newer_run)
    assert client.post(f"/runs/{newer_run}/import", headers=decider).status_code == 200

    res = client.post(f"/runs/{RUN_ID}/protocol", headers=decider)
    assert res.status_code == 409
    assert res.headers.get("X-TraceQ-Conflict") == "stale_reference_run"
