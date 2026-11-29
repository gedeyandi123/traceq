"""Integration tests (real Postgres + FastAPI TestClient) for GET /protocols/{id}/pdf."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from conftest import Databases, DemoIssuer
from fastapi.testclient import TestClient
from sqlalchemy import text as sql
from test_draft_to_protocol_api import (
    DRAFT,
    R002,
    R026,
    R030,
    protocol_draft,
)
from test_missed_numbers_api import COMPLETENESS, N003, N004
from test_missed_numbers_api import answer as dispose
from test_proposals_api import (
    RUN_ID,
    bearer,
    configured,
    decide,
    import_run,
    place,
    proposals,
    token,
)
from test_protocol_approval_api import approve, persona_token, read_by
from test_protocol_submission_api import make_ready, submit
from test_test_step_proposals import add_drafted_run

from traceq.audit import DEMO_SIGNATURE_LABEL
from traceq.db import engine
from traceq.reports import PROTOCOL_PDF_TEMPLATE_VERSION, TYPST_VERSION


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


def _pdf_text(pdf_bytes: bytes) -> str:
    doc = pdfium.PdfDocument(io.BytesIO(pdf_bytes))
    pages = [doc[i].get_textpage().get_text_bounded() for i in range(len(doc))]
    return " ".join(" ".join(pages).split())


@pytest.mark.db
def test_protocol_pdf_auth_and_status_gates_and_v1_download(
    client: TestClient,
    fresh_database: Databases,
    demo_issuer: DemoIssuer,
    decider: dict[str, str],
    reader: dict[str, str],
    approver: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 401 anonymous
    assert client.get("/protocols/1/pdf").status_code == 401

    # 404 unknown protocol
    assert client.get("/protocols/99999/pdf", headers=reader).status_code == 404

    # Start protocol (Draft) -> 409
    import_run(client, decider)
    proto = client.post(f"/runs/{RUN_ID}/protocol", headers=decider).json()
    pid = proto["id"]
    draft_res = client.get(f"/protocols/{pid}/pdf", headers=reader)
    assert draft_res.status_code == 409

    # Withdraw -> 409, then start again
    assert (
        client.post(
            f"/protocols/{pid}/withdraw",
            headers=decider,
            json={"reason": "Reset for clean approval"},
        ).status_code
        == 200
    )
    assert client.get(f"/protocols/{pid}/pdf", headers=reader).status_code == 409

    proto2 = client.post(f"/runs/{RUN_ID}/protocol", headers=decider).json()
    pid2 = proto2["id"]
    make_ready(client, decider, proto2)

    # Set IQ stage + witness_required on R002
    assert (
        client.put(
            f"/protocols/{pid2}/rows/{R002}/attributes",
            headers=decider,
            json={"stage": "IQ", "witness_required": True},
        ).status_code
        == 200
    )

    # Submit (Submitted) -> 409
    sub_view = submit(client, bearer(token(demo_issuer, decider=True)), proto2)
    assert client.get(f"/protocols/{pid2}/pdf", headers=reader).status_code == 409

    # Approve -> 200 for any signed-in user including read-only citra
    app_view = approve(client, approver, proto2, read_by(sub_view))
    sub_hash = app_view["submission"]["hash"]

    pdf_res = client.get(f"/protocols/{pid2}/pdf", headers=reader)
    assert pdf_res.status_code == 200
    assert pdf_res.headers["content-type"] == "application/pdf"
    assert (
        pdf_res.headers["content-disposition"]
        == f'attachment; filename="protocol-TP-201-{pid2}.pdf"'
    )
    assert pdf_res.headers["cache-control"] == "private, max-age=300"
    etag = pdf_res.headers["etag"]
    # The tag names the template and Typst, not only the submission: a template fix must not be
    # hidden by a 304.
    assert sub_hash in etag
    assert PROTOCOL_PDF_TEMPLATE_VERSION in etag
    assert TYPST_VERSION in etag
    assert pdf_res.content.startswith(b"%PDF-")

    # Deterministic on second download & supports If-None-Match -> 304
    pdf_res2 = client.get(f"/protocols/{pid2}/pdf", headers=decider)
    assert pdf_res2.status_code == 200
    assert pdf_res2.content == pdf_res.content

    not_modified = client.get(
        f"/protocols/{pid2}/pdf",
        headers={**reader, "If-None-Match": etag},
    )
    assert not_modified.status_code == 304
    assert not_modified.headers["etag"] == etag

    # A tag from before a template change (the bare submission hash) does not match.
    stale = client.get(
        f"/protocols/{pid2}/pdf",
        headers={**reader, "If-None-Match": f'"{sub_hash}"'},
    )
    assert stale.status_code == 200

    text = _pdf_text(pdf_res.content)
    assert "Disetujui" in text
    assert sub_hash in text
    assert DEMO_SIGNATURE_LABEL in text
    assert "Rancangan TraceQ" in text
    assert "Ditulis orang" in text
    assert "CPOB 2024 Bab 10.1" in text
    assert "Disusun oleh" in text
    assert "Ditinjau oleh" in text
    assert "Disetujui oleh" in text
    assert text.count("Hash cocok") == 2
    assert "Hash tidak cocok" not in text

    # A signature whose bound hash differs from the frozen submission must not print as valid
    # (the JSON view already says verified=false).
    with engine(fresh_database.owner).begin() as c:
        c.execute(sql("ALTER TABLE electronic_signatures DISABLE TRIGGER USER"))
        c.execute(
            sql(
                "UPDATE electronic_signatures SET content_hash = :h"
                " WHERE signature_meaning = 'prepared'"
            ),
            {"h": "f" * 64},
        )
        c.execute(sql("ALTER TABLE electronic_signatures ENABLE TRIGGER USER"))
    tampered = _pdf_text(client.get(f"/protocols/{pid2}/pdf", headers=reader).content)
    assert tampered.count("Hash tidak cocok") == 1
    assert tampered.count("Hash cocok") == 1

    # A Typst compiler warning is a clear, logged 500, not an unhandled traceback.
    def warn(_snapshot: object) -> bytes:
        raise RuntimeError("Typst emitted warnings during protocol PDF compilation: boom")

    monkeypatch.setattr("traceq.assembly.api.render_protocol_pdf", warn)
    broken = client.get(f"/protocols/{pid2}/pdf", headers={**reader, "If-None-Match": '"x"'})
    assert broken.status_code == 500
    assert "PDF" in broken.json()["detail"]
    assert "boom" not in broken.text
    assert any("boom" in r.getMessage() for r in caplog.records)


@pytest.mark.db
def test_protocol_pdf_v2_frozen_copy_renders_draft_source_and_step_mappings(
    runs: Path,
    demo_issuer: DemoIssuer,
    fresh_database: Databases,
    decider: dict[str, str],
    reader: dict[str, str],
    approver: dict[str, str],
) -> None:
    (runs / RUN_ID / "protocol_draft.json").write_text(
        json.dumps(protocol_draft()), encoding="utf-8"
    )
    client = TestClient(configured(runs, demo_issuer, fresh_database))

    import_run(client, decider)
    ps = proposals(client, decider)
    # Coverage decisions
    decide(client, decider, place(ps, "coverage", R002), decision="accepted")
    decide(client, decider, place(ps, "coverage", R026), decision="accepted")
    decide(
        client,
        decider,
        place(ps, "coverage", R030),
        decision="edited",
        coverage="site_only",
        reason="Test on site",
    )

    # Start protocol from draft
    started = client.post(f"/runs/{RUN_ID}/protocol", headers=decider, json={"from_draft": True})
    assert started.status_code == 201, started.text
    proto = started.json()
    pid = proto["id"]

    # OQ-26 is traced to [R026, R030]: map OQ-26 -> R026, OQ-40 -> R030, reject OQ-50.
    draft_steps = {s["step"]["id"]: s["proposal"] for s in proto["draft_steps"]}
    assert (
        client.put(
            f"/protocols/{pid}/draft-steps/OQ-26/mapping",
            headers=decider,
            json={"requirement": R026},
        ).status_code
        == 200
    )
    assert (
        client.put(
            f"/protocols/{pid}/draft-steps/OQ-40/mapping",
            headers=decider,
            json={"requirement": R030},
        ).status_code
        == 200
    )
    # Reject OQ-50 (citation check dropped)
    decide(client, decider, draft_steps["OQ-50"], decision="rejected", reason="Tidak terbaca")

    # Accept draft steps and criteria for R002, R026, R030
    refreshed = client.get(f"/runs/{RUN_ID}/protocol", headers=decider).json()
    for row in refreshed["rows"]:
        if row["kind"] == "test_step":
            for cand in row["candidates"]:
                decide(client, decider, cand["proposal"], decision="accepted")
                if cand["criterion_proposal"] is not None:
                    decide(client, decider, cand["criterion_proposal"], decision="accepted")
        for f in row["findings"]:
            decide(client, decider, f["proposal"], decision="accepted")
            assert (
                client.post(
                    f"/protocols/{pid}/findings/{f['proposal']['id']}/reason",
                    headers=decider,
                    json={"reason": "Diterima sesuai kondisi uji"},
                ).status_code
                == 201
            )
        if row["kind"] == "test_step":
            assert (
                client.put(
                    f"/protocols/{pid}/rows/{row['requirement']}/attributes",
                    headers=decider,
                    json={"stage": "OQ", "witness_required": False},
                ).status_code
                == 200
            )

    dispose(client, decider, proto, number=N003)
    dispose(client, decider, proto, number=N004)

    ready_view = client.get(f"/runs/{RUN_ID}/protocol", headers=decider).json()
    sub_res = client.post(
        f"/protocols/{pid}/submit",
        headers=bearer(token(demo_issuer, decider=True)),
        json={
            "expected_draft_hash": ready_view["draft_hash"],
            "expected_latest_draft_rev": ready_view["latest_draft_rev"],
        },
    )
    assert sub_res.status_code == 200, sub_res.text
    sub_json = sub_res.json()

    app_res = client.post(
        f"/protocols/{pid}/approve",
        headers=approver,
        json={
            "submission_event_id": sub_json["submission"]["event_id"],
            "hash": sub_json["submission"]["hash"],
            "expected_latest_draft_rev": sub_json["latest_draft_rev"],
        },
    )
    assert app_res.status_code == 200, app_res.text

    pdf_res = client.get(f"/protocols/{pid}/pdf", headers=reader)
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-")

    text = _pdf_text(pdf_res.content)
    assert DRAFT["doc"] in text
    assert "Draf" in text
    assert "OQ-40" in text
    assert "OQ-50" in text
    assert "< 0.8 µm" in text
