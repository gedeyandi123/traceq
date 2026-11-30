"""Tests for `scripts/demo.py --empty` and transparent demo sample preset routes (Slice 2, #510)."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from conftest import ADMIN_URL, Databases, DemoIssuer
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from test_proposals_api import bearer, token

from traceq.app.api import create_app
from traceq.app.demo import DemoSettings, bring_up, serve_args
from traceq.identity import IdentitySettings

ROOT = Path(__file__).resolve().parents[1]
DIST_CORPUS = ROOT / "dist" / "t0-2026-06-01"
DIST_PACKAGE = ROOT / "dist" / "TP-201-OQ-draft"
R10 = ROOT / "recordings" / "haiku-r10"
PACKAGE_RUN_R3 = ROOT / "recordings" / "haiku-oq-draft-r3"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _drop(name: str) -> None:
    admin = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
def demo_database(postgres_admin: object, tmp_path: Path) -> Iterator[str]:
    name = f"traceq_demo_empty_{tmp_path.name[-8:].lower().replace('-', '_')}"
    yield name
    _drop(name)


def test_no_hardcoded_tp201_in_product_package() -> None:
    """ADR 0008: product code under src/traceq/ never hardcodes 'TP-201'."""
    offenders: list[str] = []
    for path in (ROOT / "src" / "traceq").rglob("*.py"):
        if "TP-201" in path.read_text(encoding="utf-8"):
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_demo_script_exposes_empty_flag_and_serve_args_configure_presets(tmp_path: Path) -> None:
    help_proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "demo.py"), "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert help_proc.returncode == 0
    assert "--empty" in help_proc.stdout

    settings = DemoSettings(
        corpus=tmp_path / "corpus",
        equipment="TP-201",
        recordings=R10,
        uploads=tmp_path / "uploads",
        review_package=DIST_PACKAGE,
        package_recordings=PACKAGE_RUN_R3,
        empty=True,
    )
    args = serve_args(settings)
    assert "--uploads" in args
    assert "--upload-equipment" not in args
    assert args[args.index("--upload-budget-usd") + 1] == "0"
    assert args[args.index("--demo-preset-equipment") + 1] == "TP-201"


@pytest.mark.db
def test_demo_preset_routes_return_404_when_disabled(
    tmp_path: Path, demo_issuer: DemoIssuer, fresh_database: Databases
) -> None:
    identity = IdentitySettings(issuer=demo_issuer.url, audience=demo_issuer.audience)
    client = TestClient(
        create_app(tmp_path / "runs", identity=identity, database=fresh_database.app)
    )
    decider = bearer(token(demo_issuer, decider=True))
    assert client.get("/demo/presets", headers=decider).status_code == 404
    assert client.post("/demo/presets/TP-201/load-vault", headers=decider).status_code == 404
    assert (
        client.post(
            "/equipment/TP-201/drafts/demo-preset",
            headers=decider,
            json={"rev": 0},
        ).status_code
        == 404
    )


@pytest.mark.db
def test_demo_empty_boots_with_zero_equipment_and_replays_presets_at_zero_usd(
    demo_database: str, tmp_path: Path
) -> None:
    # Build a self-contained TP-201-only corpus copy + package copy so bytes match 100%
    corpus_copy = tmp_path / "corpus"
    corpus_copy.mkdir()
    raw_manifest = json.loads((DIST_CORPUS / "manifest.json").read_text(encoding="utf-8"))
    for d in raw_manifest["documents"]:
        if d["equipment"] == "TP-201":
            dest = corpus_copy / d["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(DIST_CORPUS / d["path"], dest)
    shutil.copy2(DIST_CORPUS / "manifest.json", corpus_copy / "manifest.json")

    ready = tmp_path / "ready.json"
    settings = DemoSettings(
        corpus=corpus_copy,
        equipment="TP-201",
        recordings=R10,
        runs=tmp_path / "runs",
        uploads=tmp_path / "uploads",
        database=demo_database,
        issuer_port=_free_port(),
        api_port=_free_port(),
        compose=False,
        review_package=DIST_PACKAGE,
        package_recordings=PACKAGE_RUN_R3,
        empty=True,
        ready_file=ready,
    )
    demo = bring_up(settings)
    try:
        assert demo.run_id == ""
        ready_json = json.loads(ready.read_text(encoding="utf-8"))
        assert ready_json["run_id"] == ""

        tok_resp = httpx.post(f"{demo.issuer_url}/demo/token", json={"username": "ayu"}, timeout=10)
        tok_resp.raise_for_status()
        headers = {"Authorization": f"Bearer {tok_resp.json()['access_token']}"}

        # 1. Zero equipment & zero runs at startup!
        assert httpx.get(f"{demo.api_url}/equipment", headers=headers, timeout=10).json() == []
        assert httpx.get(f"{demo.api_url}/runs", headers=headers, timeout=10).json() == []

        # 2. Presets advertise ONLY TP-201, and loading held-out or unknown tags returns 404!
        presets = httpx.get(f"{demo.api_url}/demo/presets", headers=headers, timeout=10)
        assert presets.status_code == 200, presets.text
        pdata = presets.json()
        assert pdata["enabled"] is True
        assert pdata["equipment"] == "TP-201"
        assert pdata["corpus_document_count"] == 16
        assert pdata["draft_revisions"] == [0] or 0 in pdata["draft_revisions"]

        assert (
            httpx.post(
                f"{demo.api_url}/demo/presets/OTHER-99/load-vault", headers=headers, timeout=10
            ).status_code
            == 404
        )

        # 3. Load sample Vault for TP-201 (idempotent) -> replays_at_zero_usd is True!
        loaded = httpx.post(
            f"{demo.api_url}/demo/presets/TP-201/load-vault", headers=headers, timeout=15
        )
        assert loaded.status_code == 200, loaded.text
        vbody = loaded.json()
        assert vbody["equipment"] == "TP-201"
        assert len(vbody["documents"]) == 15
        assert vbody["has_urs"] is True
        assert vbody["replays_at_zero_usd"] is True

        # Idempotent second call changes nothing
        loaded_again = httpx.post(
            f"{demo.api_url}/demo/presets/TP-201/load-vault", headers=headers, timeout=15
        )
        assert loaded_again.status_code == 200
        assert len(loaded_again.json()["documents"]) == 15

        # 4. Run Vault Analysis ($0 replay via live background worker!)
        an_resp = httpx.post(
            f"{demo.api_url}/equipment/TP-201/vault/analyze", headers=headers, timeout=10
        )
        assert an_resp.status_code == 202, an_resp.text
        job_id = an_resp.json()["id"]

        deadline = time.monotonic() + 30.0
        status = "queued"
        run_id = None
        polled: dict[str, object] = {}
        while time.monotonic() < deadline:
            polled = httpx.get(
                f"{demo.api_url}/uploads/{job_id}", headers=headers, timeout=10
            ).json()
            status = polled["status"]
            run_id = polled["run_id"]
            if status in ("succeeded", "failed"):
                break
            time.sleep(0.3)
        assert status == "succeeded", polled
        assert run_id is not None

        # 5. Also register a brand-new user Equipment on the same demo server (multi-equipment!)
        new_eq = httpx.post(
            f"{demo.api_url}/equipment",
            headers=headers,
            json={"tag": "AC-99", "name": "User Autoclave 99"},
            timeout=10,
        )
        assert new_eq.status_code == 201
    finally:
        demo.stop()
