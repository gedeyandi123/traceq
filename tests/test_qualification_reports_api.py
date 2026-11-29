"""Integration tests (real Postgres + FastAPI TestClient) for Qualification Report v3.0.0
and v1/v2 backward compatibility."""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
import pytest
from conftest import Databases, DemoIssuer
from fastapi.testclient import TestClient
from sqlalchemy import text as sql_text
from test_execution_results_api import _start_execution
from test_missed_numbers_api import COMPLETENESS
from test_proposals_api import RUN_ID, bearer, configured, token
from test_protocol_approval_api import persona_token
from test_test_step_proposals import add_drafted_run

from traceq.db import engine, transaction
from traceq.proposals.keys import digest
from traceq.reports import (
    QUALIFICATION_TEMPLATE_VERSION,
    QUALIFICATION_TEMPLATE_VERSION_V1,
    QUALIFICATION_TEMPLATE_VERSION_V2,
    TYPST_VERSION,
    parse_qualification_snapshot,
    qualification_snapshot_hash,
    render_qualification_pdf,
)

FIXTURES = Path(__file__).parent / "fixtures" / "reports"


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


def _pass_payload(step: dict[str, Any], evidence: list[str]) -> dict[str, Any]:
    acc = step["acceptance"]
    kind = acc["type"]
    if kind == "range":
        val: dict[str, Any] = {"type": "number", "value": (acc["min"] + acc["max"]) / 2}
    elif kind == "number":
        val = {"type": "number", "value": acc["value"]}
    elif kind == "one_of":
        val = {"type": "one_of", "value": acc["options"][0], "not_one_of": False}
    else:
        val = {"type": "present", "value": True}
    payload: dict[str, Any] = {"outcome_kind": "value", "value": val, "evidence": evidence}
    if step["instrument"]:
        payload["instruments"] = [
            {"identifier": step["instrument"], "calibration_due_date": "2099-12-31"}
        ]
    return payload


@pytest.mark.db
def test_qualification_report_v3_enriched_pdf_and_v1_v2_backcompat(
    client: TestClient,
    demo_issuer: DemoIssuer,
    decider: dict[str, str],
    reader: dict[str, str],
    approver: dict[str, str],
    fresh_database: Databases,
) -> None:
    ex_init = _start_execution(client, decider, approver)
    eid = ex_init["id"]
    test_rows = [r for r in ex_init["rows"] if r["kind"] == "test_step"]
    first_row = test_rows[0]
    first_req = first_row["requirement"]
    step0 = first_row["test_step"]
    acc0 = step0["acceptance"]

    # Record a failing attempt on first_req to trigger Deviation + Investigation + CAPA
    fail_val: dict[str, Any] = (
        {"type": "number", "value": float(acc0["max"]) + 50.0}
        if acc0["type"] == "range"
        else {"type": "number", "value": float(acc0["value"]) + 50.0}
        if acc0["type"] == "number"
        else {"type": "one_of", "value": "BAD-VAL", "not_one_of": True}
        if acc0["type"] == "one_of"
        else {"type": "present", "value": False}
    )
    fail_payload: dict[str, Any] = {
        "outcome_kind": "value",
        "value": fail_val,
        "evidence": ["LOG-FAIL-01"],
    }
    if step0["instrument"]:
        fail_payload["instruments"] = [
            {"identifier": step0["instrument"], "calibration_due_date": "2099-12-31"}
        ]
    att_fail = client.post(
        f"/executions/{eid}/rows/{first_req}/attempts",
        headers=decider,
        json=fail_payload,
    )
    assert att_fail.status_code == 201, att_fail.text
    dev = att_fail.json()["deviations"][0]

    # Retest pass with instrument & evidence
    pass_payload = _pass_payload(step0, ["LOG-PASS-02"])
    retest = client.post(
        f"/executions/{eid}/rows/{first_req}/retests",
        headers=decider,
        json={
            **pass_payload,
            "deviation_id": dev["id"],
            "retest_reason": "Pembersihan dan kalibrasi ulang",
        },
    )
    assert retest.status_code == 201, retest.text

    # Pass remaining rows
    for row in test_rows[1:]:
        p = _pass_payload(row["test_step"], ["LOG-OK"])
        res = client.post(
            f"/executions/{eid}/rows/{row['requirement']}/attempts",
            headers=decider,
            json=p,
        )
        assert res.status_code == 201, res.text

    # Add investigation + CAPA, submit & close deviation
    inv = client.post(
        f"/executions/{eid}/deviations/{dev['id']}/investigations",
        headers=decider,
        json={
            "investigation": "Sensor kotor akibat residu tablet; tidak berdampak pada batch.",
            "deviation_class": "minor",
            "capa": "Jadwalkan pembersihan sensor mingguan.",
        },
    )
    assert inv.status_code == 201, inv.text
    sub_dev = client.post(f"/executions/{eid}/deviations/{dev['id']}/submit", headers=decider)
    assert sub_dev.status_code == 200
    d_sub = next(item for item in sub_dev.json()["deviations"] if item["id"] == dev["id"])
    close_dev = client.post(
        f"/executions/{eid}/deviations/{dev['id']}/close",
        headers=persona_token(demo_issuer, "dewi"),
        json={
            "expected_event_id": d_sub["events"][-1]["id"],
            "expected_investigation_version": d_sub["investigations"][-1]["version"],
            "expected_content_hash": d_sub["closure_content_hash"],
        },
    )
    assert close_dev.status_code == 200, close_dev.text

    # Complete execution & approve Qualification Report
    comp = client.post(f"/executions/{eid}/complete", headers=decider)
    assert comp.status_code == 200, comp.text
    copy_hash = comp.json()["copy_hash"]

    rep_res = client.post(
        f"/executions/{eid}/qualification-reports",
        headers=persona_token(demo_issuer, "dewi"),
        json={
            "conclusion_note": "Memenuhi syarat​ setelah CAPA.",
            "expected_revision_number": 1,
            "expected_execution_copy_hash": copy_hash,
        },
    )
    assert rep_res.status_code == 201, rep_res.text
    exp = rep_res.json()["latest_export"]
    assert exp["template_version"] == QUALIFICATION_TEMPLATE_VERSION == "3.0.0"
    # The hash covers the text the PDF prints: the zero-width character typed into the note is
    # gone from the stored snapshot, not only from the page.
    assert exp["conclusion_note"] == "Memenuhi syarat setelah CAPA."
    # The same holds for what was signed: the signature verifies against its stored payload, and
    # that payload carries the printed note, not the typed one.
    assert exp["electronic_signature"]["verified"] is True
    with transaction(engine(fresh_database.owner)) as session:
        stored_payload = session.execute(
            sql_text(
                "SELECT content_payload FROM electronic_signatures WHERE report_export_id = :i"
            ),
            {"i": exp["id"]},
        ).scalar_one()
    assert stored_payload["conclusion_note"] == "Memenuhi syarat setelah CAPA."
    assert exp["electronic_signature"]["content_hash"] == digest(stored_payload)

    pdf_res = client.get(
        f"/executions/{eid}/qualification-reports/{exp['id']}/pdf",
        headers=reader,
    )
    assert pdf_res.status_code == 200
    assert hashlib.sha256(pdf_res.content).hexdigest() == exp["pdf_sha256"]

    text = _pdf_text(pdf_res.content)
    assert "Lulus" in text
    assert "LOG-PASS-02" in text
    assert "Sensor kotor akibat residu tablet" in text
    assert "Jadwalkan pembersihan sensor mingguan." in text
    assert "Ditutup" in text

    # Stored v1.0.0 and v2.0.0 exports remain loadable (exports_of / _export_of) and reproducible

    def _insert_legacy_export(
        raw_snapshot: dict[str, Any], template_version: str, snap_hash: str, pdf_sha: str
    ) -> int:
        with transaction(engine(fresh_database.owner)) as session:
            return int(
                session.execute(
                    sql_text(
                        """
                        INSERT INTO report_exports (
                            round_id, execution_id, report_kind, subject, issuer, name,
                            snapshot_json, snapshot_hash, pdf_sha256,
                            template_version, typst_version
                        ) VALUES (
                            NULL, :eid, 'qualification', 'demo-0004',
                            'https://issuer.local', 'Dewi',
                            CAST(:snap AS jsonb), :snap_hash, :pdf_sha, :tv, :typst_v
                        ) RETURNING id
                        """
                    ),
                    {
                        "eid": eid,
                        "snap": json.dumps(raw_snapshot),
                        "snap_hash": snap_hash,
                        "pdf_sha": pdf_sha,
                        "tv": template_version,
                        "typst_v": TYPST_VERSION,
                    },
                ).scalar_one()
            )

    v1_raw = json.loads((FIXTURES / "qualification_v1.json").read_text(encoding="utf-8"))
    v1_snap = parse_qualification_snapshot(v1_raw, QUALIFICATION_TEMPLATE_VERSION_V1)
    v1_pdf_sha = hashlib.sha256(
        render_qualification_pdf(v1_snap, template_version=QUALIFICATION_TEMPLATE_VERSION_V1)
    ).hexdigest()
    v1_export_id = _insert_legacy_export(
        v1_raw,
        QUALIFICATION_TEMPLATE_VERSION_V1,
        qualification_snapshot_hash(v1_snap),
        v1_pdf_sha,
    )

    v2_raw = json.loads((FIXTURES / "qualification_v2.json").read_text(encoding="utf-8"))
    v2_snap = parse_qualification_snapshot(v2_raw, QUALIFICATION_TEMPLATE_VERSION_V2)
    v2_pdf_sha = hashlib.sha256(
        render_qualification_pdf(v2_snap, template_version=QUALIFICATION_TEMPLATE_VERSION_V2)
    ).hexdigest()
    v2_export_id = _insert_legacy_export(
        v2_raw,
        QUALIFICATION_TEMPLATE_VERSION_V2,
        qualification_snapshot_hash(v2_snap),
        v2_pdf_sha,
    )

    # GET /runs/{RUN_ID}/qualification-report must validate v1, v2, and v3 without ValidationError
    list_res = client.get(f"/runs/{RUN_ID}/qualification-report", headers=reader)
    assert list_res.status_code == 200, list_res.text
    assert len(list_res.json()["exports"]) == 3

    assert (
        client.get(
            f"/executions/{eid}/qualification-reports/{v1_export_id}/pdf", headers=reader
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/executions/{eid}/qualification-reports/{v2_export_id}/pdf", headers=reader
        ).status_code
        == 200
    )
