"""Tests for `scripts/demo.py --empty` and transparent demo sample preset routes (Slice 2, #510)."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import typst
from conftest import ADMIN_URL, Databases, DemoIssuer
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from test_proposals_api import bearer, token

from traceq.ai import Response
from traceq.app.api import create_app
from traceq.app.demo import DemoSettings, bring_up, serve_args
from traceq.identity import IdentitySettings
from traceq.runs.run import run as run_pipeline

ROOT = Path(__file__).resolve().parents[1]
DIST_CORPUS = ROOT / "dist" / "t0-2026-06-01"
DIST_PACKAGE = ROOT / "dist" / "TP-201-OQ-draft"
R10 = ROOT / "recordings" / "haiku-r10"
PACKAGE_RUN_R3 = ROOT / "recordings" / "haiku-oq-draft-r3"


def _synthetic_pdf(text_body: str) -> bytes:
    src = f"#set page(width: 400pt, height: 400pt)\n{text_body}\n"
    return typst.compile(src.encode("utf-8"))


class _StubLLM:
    model = "claude-haiku-5-5"

    def complete(self, requests: object) -> list[Response]:
        out: list[Response] = []
        for req in requests:  # type: ignore[attr-defined]
            pname = req.prompt.name
            if pname == "segment":
                payload: dict[str, object] = {"requirements": []}
            elif pname == "ai_review":
                payload = {"findings": []}
            elif pname == "link":
                payload = {
                    "steps": [],
                    "rows": [],
                    "site_only": True,
                    "transport_sensitive": False,
                    "area": None,
                }
            else:
                payload = {}
            out.append(Response(json.dumps(payload), self.model, 100, 20))
        return out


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
    """ADR 0008: product code under src/traceq/ never hardcodes demo or held-out Equipment tags."""
    forbidden_tags = (
        "TP-201",
        "HSMG-101",
        "FBD-101",
        "CP-301",
        "BAL-101",
        "BAL-102",
        "SV-101",
        "CM-101",
        "MD-201",
        "DD-201",
        "BL-401",
    )
    offenders: list[str] = []
    for path in (ROOT / "src" / "traceq").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for tag in forbidden_tags:
            if tag in text:
                offenders.append(f"{path.relative_to(ROOT)}:{tag}")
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
        recordings=tmp_path / "recordings",
        uploads=tmp_path / "uploads",
        review_package=tmp_path / "pkg",
        package_recordings=tmp_path / "pkg-rec",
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
    import hashlib

    # Build a self-contained synthetic corpus + package + recordings in tmp_path (no dist/ needed)
    corpus_copy = tmp_path / "corpus"
    eq_dir = corpus_copy / "TP-201"
    eq_dir.mkdir(parents=True)
    urs_bytes = _synthetic_pdf(
        "= User Requirement Specification\n"
        "URS-TP201-001: Temperature shall remain between 2.0 and 8.0 C."
    )
    ds_bytes = _synthetic_pdf("= Datasheet\nOperating temperature range: 2.0 to 8.0 C.")
    (eq_dir / "URS-TP201_rev0.pdf").write_bytes(urs_bytes)
    (eq_dir / "DS-TP201_rev0.pdf").write_bytes(ds_bytes)
    corpus_manifest = {
        "version": "0.2.0",
        "equipment": ["TP-201"],
        "documents": [
            {
                "path": "TP-201/URS-TP201_rev0.pdf",
                "equipment": "TP-201",
                "doc_id": "URS-TP201",
                "rev": 0,
                "type": "urs",
                "language": "id",
                "format": "born_digital",
                "pages": 1,
                "bytes": len(urs_bytes),
                "sha256": hashlib.sha256(urs_bytes).hexdigest(),
            },
            {
                "path": "TP-201/DS-TP201_rev0.pdf",
                "equipment": "TP-201",
                "doc_id": "DS-TP201",
                "rev": 0,
                "type": "datasheet",
                "language": "en",
                "format": "born_digital",
                "pages": 1,
                "bytes": len(ds_bytes),
                "sha256": hashlib.sha256(ds_bytes).hexdigest(),
            },
        ],
    }
    (corpus_copy / "manifest.json").write_text(json.dumps(corpus_manifest), encoding="utf-8")

    rec_dir = tmp_path / "recordings"
    rec_dir.mkdir()
    warm_runs = tmp_path / "warm-runs"
    warm_runs.mkdir()
    run_pipeline(
        corpus_copy,
        warm_runs,
        rec_dir,
        "claude-haiku-5-5",
        equipment="TP-201",
        live=_StubLLM(),  # type: ignore[arg-type]
    )

    pkg_dir = tmp_path / "pkg"
    pkg_dir.mkdir()
    draft_bytes = _synthetic_pdf("= OQ Protocol Draft\nOQ-01: Verify temperature 2.0-8.0 C.")
    (pkg_dir / "OQ-TP201_rev0.pdf").write_bytes(draft_bytes)
    (pkg_dir / "manifest.json").write_text(
        json.dumps(
            {
                "dataset": "traceq-review-package",
                "package": "TP-201-OQ-draft",
                "version": "0.2.0",
                "equipment": "TP-201",
                "corpus": {
                    "release": "corpus-v0.2.0",
                    "version": "0.2.0",
                    "manifest_sha256": hashlib.sha256(
                        (corpus_copy / "manifest.json").read_bytes()
                    ).hexdigest(),
                },
                "documents": [
                    {
                        "path": "OQ-TP201_rev0.pdf",
                        "doc_id": "OQ-TP201",
                        "rev": 0,
                        "type": "oq_protocol",
                        "status": "Draft",
                        "language": "id",
                        "format": "born_digital",
                        "pages": 1,
                        "bytes": len(draft_bytes),
                        "sha256": hashlib.sha256(draft_bytes).hexdigest(),
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    pkg_rec = tmp_path / "pkg-recordings"
    pkg_rec.mkdir()

    ready = tmp_path / "ready.json"
    settings = DemoSettings(
        corpus=corpus_copy,
        equipment="TP-201",
        recordings=rec_dir,
        runs=tmp_path / "runs",
        uploads=tmp_path / "uploads",
        database=demo_database,
        issuer_port=_free_port(),
        api_port=_free_port(),
        compose=False,
        review_package=pkg_dir,
        package_recordings=pkg_rec,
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
        assert pdata["corpus_document_count"] == 2
        assert pdata["draft_revisions"] == [0]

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
        assert len(vbody["documents"]) == 2
        assert vbody["has_urs"] is True
        assert vbody["replays_at_zero_usd"] is True

        # Idempotent second call changes nothing
        loaded_again = httpx.post(
            f"{demo.api_url}/demo/presets/TP-201/load-vault", headers=headers, timeout=15
        )
        assert loaded_again.status_code == 200
        assert len(loaded_again.json()["documents"]) == 2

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
