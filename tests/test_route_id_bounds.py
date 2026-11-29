"""Route path IDs beyond BIGINT_MAX / INTEGER_MAX return 422, not 500 (audit S8, #437)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from traceq.execution.api import create_router as execution_router
from traceq.identity import Principal
from traceq.proposals.api import create_router as proposals_router
from traceq.rounds.api import create_router as rounds_router

_TOO_BIG = 2**63
_TOO_BIG_INT32 = 2**31


def _principal() -> Principal:
    return Principal(
        subject="sub",
        issuer="iss",
        name="Test User",
        roles=frozenset({"reviewer", "approver", "executor", "witness"}),
    )


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    runs = tmp_path / "runs"
    runs.mkdir()
    app = FastAPI()
    app.include_router(proposals_router(runs, None, _principal))
    app.include_router(execution_router(None, _principal, fresh_auth=lambda p: p))
    app.include_router(rounds_router(runs, None, _principal))
    return TestClient(app)


_ROUTES: list[tuple[str, str, dict[str, Any] | None]] = [
    # execution/api.py
    ("post", f"/protocols/{_TOO_BIG}/execution", None),
    ("post", "/protocols/0/execution", None),
    ("post", f"/executions/{_TOO_BIG}/rows/R001/attempts", {}),
    ("post", f"/executions/{_TOO_BIG}/rows/R001/attempts/1/corrections", {}),
    ("post", f"/executions/1/rows/R001/attempts/{_TOO_BIG_INT32}/corrections", {}),
    ("post", f"/executions/{_TOO_BIG}/rows/R001/retests", {}),
    ("post", f"/executions/{_TOO_BIG}/deviations", {}),
    ("post", f"/executions/{_TOO_BIG}/deviations/1/investigations", {}),
    ("post", f"/executions/1/deviations/{_TOO_BIG}/investigations", {}),
    ("post", f"/executions/{_TOO_BIG}/deviations/1/submit", None),
    ("post", f"/executions/1/deviations/{_TOO_BIG}/submit", None),
    ("post", f"/executions/{_TOO_BIG}/deviations/1/close", {}),
    ("post", f"/executions/1/deviations/{_TOO_BIG}/close", {}),
    ("post", f"/executions/{_TOO_BIG}/deviations/1/return", {}),
    ("post", f"/executions/1/deviations/{_TOO_BIG}/return", {}),
    ("post", f"/executions/{_TOO_BIG}/rows/R001/attempts/1/witness", {}),
    ("post", f"/executions/1/rows/R001/attempts/{_TOO_BIG_INT32}/witness", {}),
    ("post", f"/executions/{_TOO_BIG}/complete", None),
    ("post", f"/executions/{_TOO_BIG}/qualification-reports", {}),
    ("get", f"/executions/{_TOO_BIG}/qualification-reports/1/pdf", None),
    ("get", f"/executions/1/qualification-reports/{_TOO_BIG}/pdf", None),
    # rounds/api.py
    ("post", f"/rounds/{_TOO_BIG}/close", {}),
    ("post", "/rounds/0/close", {}),
    ("post", f"/rounds/{_TOO_BIG}/exports", None),
    ("get", f"/rounds/{_TOO_BIG}/exports/1/pdf", None),
    ("get", f"/rounds/1/exports/{_TOO_BIG}/pdf", None),
    # proposals/api.py
    ("post", f"/runs/some-run/proposals/{_TOO_BIG}/decisions", {"decision": "accepted"}),
    ("post", "/runs/some-run/proposals/0/decisions", {"decision": "accepted"}),
]


@pytest.mark.parametrize(("method", "path", "body"), _ROUTES)
def test_route_path_ids_out_of_range_return_422(
    client: TestClient,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    r = (
        client.request(method, path, json=body)
        if body is not None
        else client.request(method, path)
    )
    assert r.status_code == 422, f"{method} {path} -> {r.status_code}: {r.text}"
    assert any(e["loc"][0] == "path" for e in r.json()["detail"])
