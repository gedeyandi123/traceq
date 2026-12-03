"""DB & CLI integration tests for Audit Trail Phase 3 Slice 1b (#546, Part of #543)."""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import urllib.parse
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.sax.saxutils import escape

import pytest
from conftest import Databases

from traceq.app.cli import main as cli_main
from traceq.audit import Actor, append
from traceq.db import engine, transaction

ALICE = Actor(subject="sub-alice", issuer="http://127.0.0.1:9000", name="Alice Pratama")


def _append_entries(db: Databases, count: int) -> None:
    with transaction(engine(db.app)) as s:
        for i in range(count):
            append(s, ALICE, "step recorded", "proposal", f"p-{i}", new={"i": i})


# --- LocalCheckpointSink + CLI + traceq_auditor -----------------------------------------


def test_cli_export_head_and_verify_roundtrip_with_auditor_role(
    fresh_database: Databases,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cp_dir = tmp_path / "checkpoints"
    auditor_url = fresh_database.auditor.render_as_string(hide_password=False)
    monkeypatch.setenv("TRACEQ_AUDIT_DATABASE_URL", auditor_url)
    monkeypatch.delenv("TRACEQ_DATABASE_URL", raising=False)

    # Empty DB: export-head skips no-op; verify exits 0.
    assert cli_main(["audit", "export-head", "--checkpoint-dir", str(cp_dir), "--json"]) == 0
    skip_empty = json.loads(capsys.readouterr().out)
    assert skip_empty["exported"] is False
    assert list(cp_dir.glob("checkpoint-*.json")) == []

    assert cli_main(["audit", "verify", "--json"]) == 0
    empty_ver = json.loads(capsys.readouterr().out)
    assert empty_ver["valid"] is True
    assert empty_ver["checked_rows"] == 0

    # Insert 2 entries, export checkpoint 1, verify round-trip.
    _append_entries(fresh_database, 2)
    assert (
        cli_main(
            [
                "audit",
                "export-head",
                "--checkpoint-dir",
                str(cp_dir),
                "--instance-label",
                "plant-01",
                "--json",
            ]
        )
        == 0
    )
    exp1 = json.loads(capsys.readouterr().out)
    assert exp1["exported"] is True
    assert exp1["checkpoint"]["checkpoint_seq"] == 1
    assert exp1["checkpoint"]["chain_seq"] == 2
    assert exp1["checkpoint"]["instance_label"] == "plant-01"

    assert cli_main(["audit", "verify", "--checkpoint-dir", str(cp_dir), "--json"]) == 0
    ver1 = json.loads(capsys.readouterr().out)
    assert ver1["valid"] is True
    assert ver1["checked_rows"] == 2
    assert ver1["off_db_checked"] is True
    assert ver1["checkpoints_checked"] == 1

    # No-op export skips without --force.
    assert cli_main(["audit", "export-head", "--checkpoint-dir", str(cp_dir), "--json"]) == 0
    noop = json.loads(capsys.readouterr().out)
    assert noop["exported"] is False
    assert not (cp_dir / "checkpoint-00000002.json").exists()

    # --force exports checkpoint 2 at the same chain_seq, chained to checkpoint 1.
    assert (
        cli_main(["audit", "export-head", "--checkpoint-dir", str(cp_dir), "--force", "--json"])
        == 0
    )
    forced = json.loads(capsys.readouterr().out)
    assert forced["exported"] is True
    assert forced["checkpoint"]["checkpoint_seq"] == 2
    assert forced["checkpoint"]["chain_seq"] == 2
    assert forced["checkpoint"]["prev_checkpoint_sha256"] == exp1["checkpoint"]["checkpoint_sha256"]

    # Append 1 more entry, verify fallback to TRACEQ_DATABASE_URL works too.
    monkeypatch.delenv("TRACEQ_AUDIT_DATABASE_URL")
    monkeypatch.setenv("TRACEQ_DATABASE_URL", auditor_url)
    _append_entries(fresh_database, 1)
    assert cli_main(["audit", "export-head", "--checkpoint-dir", str(cp_dir), "--json"]) == 0
    exp3 = json.loads(capsys.readouterr().out)
    assert exp3["checkpoint"]["checkpoint_seq"] == 3
    assert exp3["checkpoint"]["chain_seq"] == 3

    assert cli_main(["audit", "verify", "--checkpoint-dir", str(cp_dir), "--json"]) == 0
    ver3 = json.loads(capsys.readouterr().out)
    assert ver3["valid"] is True
    assert ver3["checked_rows"] == 3
    assert ver3["checkpoints_checked"] == 3


def test_cli_detects_db_rollback_when_in_db_chain_looks_valid(
    fresh_database: Databases,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from sqlalchemy import text

    cp_dir = tmp_path / "checkpoints"
    monkeypatch.setenv(
        "TRACEQ_AUDIT_DATABASE_URL",
        fresh_database.auditor.render_as_string(hide_password=False),
    )

    _append_entries(fresh_database, 3)
    assert cli_main(["audit", "export-head", "--checkpoint-dir", str(cp_dir)]) == 0
    capsys.readouterr()

    # Simulate DB rollback to chain_seq=2 (in-DB chain 1..2 remains internally consistent).
    with engine(fresh_database.owner).begin() as c:
        c.execute(text("ALTER TABLE audit_trail DISABLE TRIGGER audit_trail_append_only"))
        c.execute(text("DELETE FROM audit_trail WHERE chain_seq = 3"))
        c.execute(text("ALTER TABLE audit_trail ENABLE TRIGGER audit_trail_append_only"))

    # Without off-DB checkpoints, in-DB chain 1..2 looks valid; WITH checkpoints it fails (exit 2).
    assert cli_main(["audit", "verify"]) == 0
    capsys.readouterr()

    assert cli_main(["audit", "verify", "--checkpoint-dir", str(cp_dir)]) == 2
    err = capsys.readouterr().err
    assert "rollback" in err.lower()

    # export-head also fails closed on rollback.
    assert cli_main(["audit", "export-head", "--checkpoint-dir", str(cp_dir)]) == 2
    assert "rollback" in capsys.readouterr().err.lower()


def test_cli_detects_dba_rechain_tamper_against_off_db_checkpoint(
    fresh_database: Databases,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from sqlalchemy import text

    cp_dir = tmp_path / "checkpoints"
    monkeypatch.setenv(
        "TRACEQ_AUDIT_DATABASE_URL",
        fresh_database.auditor.render_as_string(hide_password=False),
    )

    _append_entries(fresh_database, 3)
    assert cli_main(["audit", "export-head", "--checkpoint-dir", str(cp_dir)]) == 0
    capsys.readouterr()

    # Simulate DBA rewriting row 2 AND re-computing valid Postgres chain hashes through row 3.
    with engine(fresh_database.owner).begin() as c:
        c.execute(text("ALTER TABLE audit_trail DISABLE TRIGGER audit_trail_append_only"))
        c.execute(text("UPDATE audit_trail SET reason = 're-chained' WHERE chain_seq = 2"))
        c.execute(
            text(
                "UPDATE audit_trail SET entry_hash = public.compute_audit_trail_entry_hash("
                "  hash_scheme_version, chain_seq, prev_hash, id, at, subject, issuer,"
                "  name, action, record_type, record_id, old_value, new_value, reason"
                ") WHERE chain_seq = 2"
            )
        )
        c.execute(
            text(
                "UPDATE audit_trail SET prev_hash = ("
                "  SELECT entry_hash FROM audit_trail WHERE chain_seq = 2"
                ") WHERE chain_seq = 3"
            )
        )
        c.execute(
            text(
                "UPDATE audit_trail SET entry_hash = public.compute_audit_trail_entry_hash("
                "  hash_scheme_version, chain_seq, prev_hash, id, at, subject, issuer,"
                "  name, action, record_type, record_id, old_value, new_value, reason"
                ") WHERE chain_seq = 3"
            )
        )
        c.execute(text("ALTER TABLE audit_trail ENABLE TRIGGER audit_trail_append_only"))

    # In-DB verify alone passes because the DBA re-chained everything cleanly!
    assert cli_main(["audit", "verify"]) == 0
    capsys.readouterr()

    # Off-DB verify catches the mismatch at chain_seq=3.
    assert cli_main(["audit", "verify", "--checkpoint-dir", str(cp_dir)]) == 2
    err = capsys.readouterr().err
    assert "mismatch" in err.lower()


# --- Local S3 Object Lock HTTP Stub Server + CLI Round-Trip ----------------------------


@dataclass
class _StubS3State:
    bucket: str = "audit-worm"
    objects: dict[str, list[tuple[str, bytes, str, str]]] = field(default_factory=dict)
    delete_markers: list[tuple[str, str]] = field(default_factory=list)
    version_counter: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


@contextmanager
def _s3_stub_server() -> Iterator[tuple[str, _StubS3State]]:
    state = _StubS3State()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _parse(self) -> tuple[str, dict[str, list[str]]]:
            split = urllib.parse.urlsplit(self.path)
            qs = urllib.parse.parse_qs(split.query, keep_blank_values=True)
            return urllib.parse.unquote(split.path), qs

        def do_PUT(self) -> None:
            path, _ = self._parse()
            prefix = f"/{state.bucket}/"
            if not path.startswith(prefix):
                self.send_response(404)
                self.end_headers()
                return
            key = path[len(prefix) :]
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)

            auth = self.headers.get("Authorization", "")
            if not auth.startswith("AWS4-HMAC-SHA256 "):
                self.send_response(403)
                self.end_headers()
                return
            expected_sha = hashlib.sha256(body).hexdigest()
            if self.headers.get("x-amz-content-sha256") != expected_sha:
                self.send_response(400)
                self.end_headers()
                return
            md5_digest = hashlib.md5(body, usedforsecurity=False).digest()
            expected_md5 = base64.b64encode(md5_digest).decode("ascii")
            if self.headers.get("content-md5") != expected_md5:
                self.send_response(400)
                self.end_headers()
                return
            lock_mode = self.headers.get("x-amz-object-lock-mode")
            retain_until = self.headers.get("x-amz-object-lock-retain-until-date")
            if not lock_mode or not retain_until:
                self.send_response(400)
                self.end_headers()
                return

            with state.lock:
                if self.headers.get("if-none-match") == "*" and key in state.objects:
                    self.send_response(412)
                    self.end_headers()
                    return
                state.version_counter += 1
                vid = f"v{state.version_counter}"
                state.objects.setdefault(key, []).append((vid, body, lock_mode, retain_until))

            self.send_response(200)
            self.send_header("x-amz-version-id", vid)
            self.end_headers()

        def do_HEAD(self) -> None:
            path, _ = self._parse()
            prefix = f"/{state.bucket}/"
            if not path.startswith(prefix):
                self.send_response(404)
                self.end_headers()
                return
            key = path[len(prefix) :]
            with state.lock:
                versions = state.objects.get(key)
                if not versions:
                    self.send_response(404)
                    self.end_headers()
                    return
                vid, body, lock_mode, retain_until = versions[-1]
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("x-amz-version-id", vid)
            self.send_header("x-amz-object-lock-mode", lock_mode)
            self.send_header("x-amz-object-lock-retain-until-date", retain_until)
            self.end_headers()

        def do_GET(self) -> None:
            path, qs = self._parse()
            if path == f"/{state.bucket}" and "versions" in qs:
                key_prefix = qs.get("prefix", [""])[0]
                key_marker = qs.get("key-marker", [None])[0]
                with state.lock:
                    all_versions: list[tuple[str, str]] = []
                    for k in sorted(state.objects):
                        if key_prefix and not k.startswith(key_prefix):
                            continue
                        for vid, _, _, _ in state.objects[k]:
                            all_versions.append((k, vid))
                    dms = [
                        (k, vid)
                        for k, vid in state.delete_markers
                        if not key_prefix or k.startswith(key_prefix)
                    ]

                if key_marker is not None:
                    start = next(
                        (idx + 1 for idx, (k, _) in enumerate(all_versions) if k == key_marker),
                        len(all_versions),
                    )
                    page = all_versions[start : start + 1]
                    has_more = start + 1 < len(all_versions)
                else:
                    page = all_versions[:1]
                    has_more = len(all_versions) > 1

                parts = [
                    '<?xml version="1.0" encoding="UTF-8"?>',
                    '<ListVersionsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">',
                    f"<IsTruncated>{'true' if has_more else 'false'}</IsTruncated>",
                ]
                if has_more and page:
                    parts.append(f"<NextKeyMarker>{escape(page[-1][0])}</NextKeyMarker>")
                    parts.append(
                        f"<NextVersionIdMarker>{escape(page[-1][1])}</NextVersionIdMarker>"
                    )
                for k, vid in page:
                    parts.append(
                        f"<Version><Key>{escape(k)}</Key><VersionId>{escape(vid)}</VersionId></Version>"
                    )
                if not has_more:
                    for k, vid in dms:
                        parts.append(
                            f"<DeleteMarker><Key>{escape(k)}</Key>"
                            f"<VersionId>{escape(vid)}</VersionId></DeleteMarker>"
                        )
                parts.append("</ListVersionsResult>")
                xml_bytes = "".join(parts).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/xml")
                self.send_header("Content-Length", str(len(xml_bytes)))
                self.end_headers()
                self.wfile.write(xml_bytes)
                return

            prefix = f"/{state.bucket}/"
            if path.startswith(prefix):
                key = path[len(prefix) :]
                req_vid = qs.get("versionId", [None])[0]
                with state.lock:
                    versions = state.objects.get(key)
                    if not versions:
                        self.send_response(404)
                        self.end_headers()
                        return
                    match = (
                        next((v for v in versions if v[0] == req_vid), None)
                        if req_vid
                        else versions[-1]
                    )
                if match is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                body = match[1]
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        yield f"http://127.0.0.1:{port}", state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_cli_s3_object_lock_roundtrip_and_version_shadowing_failure(
    fresh_database: Databases,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv(
        "TRACEQ_AUDIT_DATABASE_URL",
        fresh_database.auditor.render_as_string(hide_password=False),
    )
    monkeypatch.setenv("TRACEQ_S3_ACCESS_KEY_ID", "stub-access-key")
    monkeypatch.setenv("TRACEQ_S3_SECRET_ACCESS_KEY", "stub-secret-key")
    monkeypatch.setenv("TRACEQ_S3_SESSION_TOKEN", "stub-session-token")

    with _s3_stub_server() as (endpoint, s3_state):
        _append_entries(fresh_database, 2)
        base_s3_args = [
            "--s3-bucket",
            "audit-worm",
            "--s3-endpoint",
            endpoint,
            "--s3-prefix",
            "plant-a",
            "--s3-allow-insecure-loopback",
        ]
        assert cli_main(["audit", "export-head", *base_s3_args, "--json"]) == 0
        out1 = json.loads(capsys.readouterr().out)
        assert out1["exported"] is True
        assert out1["location"] == "s3://audit-worm/plant-a/checkpoint-00000001.json"

        _append_entries(fresh_database, 1)
        assert cli_main(["audit", "export-head", *base_s3_args, "--json"]) == 0
        out2 = json.loads(capsys.readouterr().out)
        assert out2["checkpoint"]["checkpoint_seq"] == 2

        # Paginated ListObjectVersions verification (1 version per page in stub).
        assert cli_main(["audit", "verify", *base_s3_args, "--json"]) == 0
        ver = json.loads(capsys.readouterr().out)
        assert ver["valid"] is True
        assert ver["checkpoints_checked"] == 2

        # Inject a shadowing version on checkpoint 1 -> verify MUST fail (exit 2).
        key1 = "plant-a/checkpoint-00000001.json"
        with s3_state.lock:
            s3_state.objects[key1].append(("v-shadow", b"{}", "COMPLIANCE", "2099-01-01T00:00:00Z"))
        assert cli_main(["audit", "verify", *base_s3_args]) == 2
        assert "multiple versions" in capsys.readouterr().err

        # Remove shadow version, inject DeleteMarker -> verify MUST fail (exit 2).
        with s3_state.lock:
            s3_state.objects[key1].pop()
            s3_state.delete_markers.append((key1, "dm-1"))
        assert cli_main(["audit", "verify", *base_s3_args]) == 2
        assert "delete marker" in capsys.readouterr().err
