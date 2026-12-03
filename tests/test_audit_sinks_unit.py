"""Fast unit tests for SigV4 signing, ChainHeadCheckpoint, local/S3 sinks, and CLI validation."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from traceq.app.cli import main as cli_main
from traceq.audit.chain import HASH_SCHEME_VERSION_V1
from traceq.audit.sigv4 import (
    SigV4Credentials,
    canonical_query_string,
    derive_signing_key,
    format_host_header,
    scrub_secrets,
    sign_sigv4,
    uri_encode,
)
from traceq.audit.sinks import (
    GENESIS_CHECKPOINT_HASH,
    ChainHeadCheckpoint,
    ChainHeadSink,
    CheckpointIntegrityError,
    CheckpointStorageError,
    LocalCheckpointSink,
    S3ObjectLockSink,
    verify_checkpoint_chain,
)

# Split official AWS documentation example credentials so secret scanners do not trigger.
_AWS_EXAMPLE_ACCESS_KEY = "".join(("AKIA", "IOSFODNN7EXAMPLE"))
_AWS_EXAMPLE_SECRET_KEY = "".join(("wJalrXUtnFEMI/K7MDENG/", "bPxRfiCYEXAMPLEKEY"))


def _make_checkpoint(
    seq: int = 1,
    *,
    chain_seq: int = 1,
    entry_id: int | None = 1,
    entry_at: datetime | None = datetime(2026, 12, 3, 1, 2, 3, 456000, tzinfo=UTC),
    entry_hash: str = "a" * 64,
    prev_checkpoint_sha256: str = GENESIS_CHECKPOINT_HASH,
    exported_at: datetime = datetime(2026, 12, 3, 2, 0, 0, tzinfo=UTC),
    instance_label: str = "plant-a",
) -> ChainHeadCheckpoint:
    return ChainHeadCheckpoint.create(
        checkpoint_seq=seq,
        exported_at=exported_at,
        instance_label=instance_label,
        chain_seq=chain_seq,
        entry_id=entry_id,
        entry_at=entry_at,
        entry_hash=entry_hash,
        hash_scheme_version=HASH_SCHEME_VERSION_V1,
        prev_checkpoint_sha256=prev_checkpoint_sha256,
    )


# --- AWS SigV4 Official Test Vectors ---------------------------------------------------


def test_sigv4_official_vector_get_object() -> None:
    creds = SigV4Credentials(
        access_key_id=_AWS_EXAMPLE_ACCESS_KEY,
        secret_access_key=_AWS_EXAMPLE_SECRET_KEY,
    )
    ts = datetime(2013, 5, 24, 0, 0, 0, tzinfo=UTC)
    signed = sign_sigv4(
        method="GET",
        canonical_uri="/test.txt",
        query_params=(),
        host="examplebucket.s3.amazonaws.com",
        headers={"range": "bytes=0-9"},
        payload=b"",
        credentials=creds,
        region="us-east-1",
        service="s3",
        timestamp=ts,
    )

    empty_sha256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    expected_canonical = (
        "GET\n"
        "/test.txt\n"
        "\n"
        "host:examplebucket.s3.amazonaws.com\n"
        "range:bytes=0-9\n"
        f"x-amz-content-sha256:{empty_sha256}\n"
        "x-amz-date:20130524T000000Z\n"
        "\n"
        "host;range;x-amz-content-sha256;x-amz-date\n"
        f"{empty_sha256}"
    )
    assert signed.canonical_request == expected_canonical
    assert signed.credential_scope == "20130524/us-east-1/s3/aws4_request"
    assert signed.signed_headers == "host;range;x-amz-content-sha256;x-amz-date"
    assert signed.signature == "f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    assert signed.headers["authorization"] == (
        f"AWS4-HMAC-SHA256 Credential={_AWS_EXAMPLE_ACCESS_KEY}/20130524/us-east-1/s3/aws4_request,"
        "SignedHeaders=host;range;x-amz-content-sha256;x-amz-date,"
        "Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41"
    )
    assert signed.headers["x-amz-content-sha256"] == empty_sha256
    assert signed.headers["x-amz-content-sha256"] != "UNSIGNED-PAYLOAD"


def test_sigv4_official_vector_put_object() -> None:
    creds = SigV4Credentials(
        access_key_id=_AWS_EXAMPLE_ACCESS_KEY,
        secret_access_key=_AWS_EXAMPLE_SECRET_KEY,
    )
    ts = datetime(2013, 5, 24, 0, 0, 0, tzinfo=UTC)
    signed = sign_sigv4(
        method="PUT",
        canonical_uri=uri_encode("/test$file.text", encode_slash=False),
        query_params=(),
        host="examplebucket.s3.amazonaws.com",
        headers={
            "Date": "Fri, 24 May 2013 00:00:00 GMT",
            "X-Amz-Storage-Class": "REDUCED_REDUNDANCY",
        },
        payload=b"Welcome to Amazon S3.",
        credentials=creds,
        region="us-east-1",
        service="s3",
        timestamp=ts,
    )
    assert signed.signature == "98ad721746da40c64f1a55b78f14c238d841ea1380cd77a1b5971af0ece108bd"
    assert (
        signed.headers["x-amz-content-sha256"]
        == "44ce7dd67c959e0d3524ffac1771dfbba87d2b6b4b4e99e42034a8b803f8b072"
    )


def test_sigv4_official_vector_get_bucket_list_objects() -> None:
    creds = SigV4Credentials(
        access_key_id=_AWS_EXAMPLE_ACCESS_KEY,
        secret_access_key=_AWS_EXAMPLE_SECRET_KEY,
    )
    ts = datetime(2013, 5, 24, 0, 0, 0, tzinfo=UTC)
    signed = sign_sigv4(
        method="GET",
        canonical_uri="/",
        query_params=[("prefix", "J"), ("max-keys", "2")],
        host="examplebucket.s3.amazonaws.com",
        headers={},
        payload=b"",
        credentials=creds,
        region="us-east-1",
        service="s3",
        timestamp=ts,
    )
    assert canonical_query_string([("prefix", "J"), ("max-keys", "2")]) == "max-keys=2&prefix=J"
    assert signed.signature == "34b48302e7b5fa45bde8084f4b7868a86f0a534bc59db6670ed5711ef69dc6f7"


def test_sigv4_session_token_signing_key_and_helpers() -> None:
    key = derive_signing_key(_AWS_EXAMPLE_SECRET_KEY, "20130524", "us-east-1", "s3")
    assert len(key) == 32
    assert format_host_header("https", "S3.Example.COM", 443) == "s3.example.com"
    assert format_host_header("https", "S3.Example.COM", 8443) == "s3.example.com:8443"
    assert format_host_header("http", "127.0.0.1", 80) == "127.0.0.1"
    assert format_host_header("http", "127.0.0.1", 9000) == "127.0.0.1:9000"

    creds = SigV4Credentials(
        access_key_id="test-key",
        secret_access_key="test-secret",
        session_token="test-session-tok",
    )
    signed = sign_sigv4(
        method="HEAD",
        canonical_uri="/bucket/key",
        query_params=(),
        host="127.0.0.1:9000",
        headers={"X-Custom": "  foo   bar  "},
        payload=b"",
        credentials=creds,
        region="us-east-1",
        timestamp=datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC),
    )
    assert signed.headers["x-amz-security-token"] == "test-session-tok"
    assert "x-amz-security-token" in signed.signed_headers
    assert "x-custom:foo bar\n" in signed.canonical_request


# --- ChainHeadCheckpoint Model & Verification -----------------------------------------


def test_checkpoint_canonical_hash_and_tamper_detection() -> None:
    cp1 = _make_checkpoint(1, chain_seq=5, entry_id=10, entry_hash="b" * 64)
    raw = cp1.to_dict()
    assert raw["schema_version"] == 1
    assert raw["checkpoint_seq"] == 1
    assert raw["prev_checkpoint_sha256"] == GENESIS_CHECKPOINT_HASH
    assert len(cp1.checkpoint_sha256) == 64

    parsed = ChainHeadCheckpoint.from_json_bytes(cp1.to_json_bytes())
    assert parsed == cp1

    # Tampering any field must fail verification.
    tampered = dict(raw)
    tampered["chain_seq"] = 6
    with pytest.raises(CheckpointIntegrityError, match="checkpoint_sha256 mismatch"):
        ChainHeadCheckpoint.from_dict(tampered)

    # Extra or missing keys must fail.
    extra = dict(raw)
    extra["unexpected"] = 1
    with pytest.raises(CheckpointIntegrityError, match="keys"):
        ChainHeadCheckpoint.from_dict(extra)

    # Bool masquerading as int must fail.
    bool_seq = dict(raw)
    bool_seq["chain_seq"] = True
    with pytest.raises(CheckpointIntegrityError):
        ChainHeadCheckpoint.from_dict(bool_seq)


def test_verify_checkpoint_chain_detects_gaps_broken_links_and_inconsistency() -> None:
    cp1 = _make_checkpoint(1, chain_seq=3, entry_id=3, entry_hash="1" * 64)
    cp2 = _make_checkpoint(
        2,
        chain_seq=5,
        entry_id=5,
        entry_hash="2" * 64,
        prev_checkpoint_sha256=cp1.checkpoint_sha256,
    )
    verify_checkpoint_chain([cp1, cp2])

    # Gap in checkpoint_seq.
    cp3 = _make_checkpoint(
        3,
        chain_seq=6,
        entry_id=6,
        entry_hash="3" * 64,
        prev_checkpoint_sha256=cp2.checkpoint_sha256,
    )
    with pytest.raises(CheckpointIntegrityError, match="gap"):
        verify_checkpoint_chain([cp1, cp3])

    # Broken prev_checkpoint_sha256.
    bad_link = _make_checkpoint(
        2,
        chain_seq=5,
        entry_id=5,
        entry_hash="2" * 64,
        prev_checkpoint_sha256="f" * 64,
    )
    with pytest.raises(CheckpointIntegrityError, match="prev_checkpoint_sha256"):
        verify_checkpoint_chain([cp1, bad_link])

    # Same chain_seq (--force) with mismatched entry_hash must fail.
    bad_force = _make_checkpoint(
        2,
        chain_seq=3,
        entry_id=3,
        entry_hash="9" * 64,
        prev_checkpoint_sha256=cp1.checkpoint_sha256,
    )
    with pytest.raises(CheckpointIntegrityError, match="entry_hash"):
        verify_checkpoint_chain([cp1, bad_force])


# --- LocalCheckpointSink ----------------------------------------------------------------


def test_local_checkpoint_sink_atomic_monotonic_readonly_and_chain(tmp_path: Path) -> None:
    sink_dir = tmp_path / "checkpoints"
    sink: ChainHeadSink = LocalCheckpointSink(sink_dir)
    assert isinstance(sink, LocalCheckpointSink)
    assert sink.latest() is None
    assert sink.list_checkpoints() == []
    # Read-only inspection should not even create missing directory.
    assert not sink_dir.exists()

    cp1 = _make_checkpoint(1, chain_seq=10, entry_id=10, entry_hash="a" * 64)
    p1 = Path(sink.write(cp1))
    assert p1.name == "checkpoint-00000001.json"
    assert (p1.stat().st_mode & 0o222) == 0

    cp2 = _make_checkpoint(
        2,
        chain_seq=12,
        entry_id=12,
        entry_hash="b" * 64,
        prev_checkpoint_sha256=cp1.checkpoint_sha256,
    )
    p2 = Path(sink.write(cp2))
    assert p2.name == "checkpoint-00000002.json"
    assert (p2.stat().st_mode & 0o222) == 0

    # No stray temp files remain.
    leftover_tmp = [p for p in sink_dir.iterdir() if p.name.startswith(".tmp-checkpoint-")]
    assert leftover_tmp == []

    listed = sink.list_checkpoints()
    assert listed == [cp1, cp2]
    assert sink.latest() == cp2


def test_local_checkpoint_sink_rejects_traversal_symlinks_and_broken_chain(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(CheckpointStorageError, match="traversal"):
        LocalCheckpointSink(tmp_path / "a" / ".." / "b")

    # Deterministic symlink rejection coverage (works even without Windows symlink privileges).
    sym_dir = tmp_path / "sym_dir"
    sym_dir.mkdir()
    orig_is_symlink = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == sym_dir or orig_is_symlink(self))
    with pytest.raises(CheckpointStorageError, match="symlink"):
        LocalCheckpointSink(sym_dir)
    monkeypatch.undo()

    real_dir = tmp_path / "real"
    real_dir.mkdir()
    sink = LocalCheckpointSink(real_dir)
    cp1 = _make_checkpoint(1)
    sink.write(cp1)
    fake_cp2 = real_dir / "checkpoint-00000002.json"
    fake_cp2.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(Path, "is_symlink", lambda self: self == fake_cp2 or orig_is_symlink(self))
    with pytest.raises(CheckpointStorageError, match="symlink"):
        sink.list_checkpoints()
    monkeypatch.undo()
    fake_cp2.unlink()

    # Exercise real OS symlinks when permitted by the host OS.
    link_dir = tmp_path / "link_dir"
    try:
        link_dir.symlink_to(real_dir, target_is_directory=True)
    except OSError:
        return

    with pytest.raises(CheckpointStorageError, match="symlink"):
        LocalCheckpointSink(link_dir)

    other = tmp_path / "outside.json"
    other.write_text("{}", encoding="utf-8")
    (real_dir / "checkpoint-00000002.json").symlink_to(other)
    with pytest.raises(CheckpointStorageError, match="symlink"):
        sink.list_checkpoints()


def test_local_checkpoint_sink_enforces_exclusive_os_file_lock(tmp_path: Path) -> None:
    sink_dir = tmp_path / "locked"
    sink_dir.mkdir()
    lock_file = sink_dir / ".checkpoint.lock"
    fd = os.open(lock_file, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        contended_sink = LocalCheckpointSink(sink_dir, lock_timeout_seconds=0.15)
        cp1 = _make_checkpoint(1)
        with pytest.raises(CheckpointStorageError, match="lock"):
            contended_sink.write(cp1)
    finally:
        if sys.platform == "win32":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)

    # Once unlocked, write succeeds.
    LocalCheckpointSink(sink_dir, lock_timeout_seconds=1.0).write(_make_checkpoint(1))


# --- S3ObjectLockSink -------------------------------------------------------------------


def test_s3_sink_tls_and_redirect_and_secret_scrubbing() -> None:
    creds = SigV4Credentials(
        access_key_id="AKIASECRETKEYID123",
        secret_access_key="super-secret-access-key-value",
        session_token="super-secret-session-token",
    )
    assert "AKIASECRETKEYID123" not in repr(creds)
    assert "super-secret-access-key-value" not in repr(creds)
    assert "super-secret-session-token" not in repr(creds)

    # Plain HTTP refused for non-loopback and for loopback without opt-in.
    with pytest.raises(CheckpointStorageError, match="https"):
        S3ObjectLockSink(
            endpoint_url="http://s3.internal.example:9000",
            bucket="audit-worm",
            region="us-east-1",
            credentials=creds,
        )
    with pytest.raises(CheckpointStorageError, match="https"):
        S3ObjectLockSink(
            endpoint_url="http://127.0.0.1:9000",
            bucket="audit-worm",
            region="us-east-1",
            credentials=creds,
        )
    with pytest.raises(CheckpointStorageError, match="loopback"):
        S3ObjectLockSink(
            endpoint_url="http://10.0.0.5:9000",
            bucket="audit-worm",
            region="us-east-1",
            credentials=creds,
            allow_insecure_loopback=True,
        )
    with pytest.raises(CheckpointStorageError, match="credentials"):
        S3ObjectLockSink(
            endpoint_url="https://user:pass@s3.example.com",
            bucket="audit-worm",
            region="us-east-1",
            credentials=creds,
        )

    # Redirect must NOT be followed and must raise CheckpointStorageError.
    def redirect_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(307, headers={"Location": "https://evil.example/redirect"})

    sink = S3ObjectLockSink(
        endpoint_url="https://s3.example.com",
        bucket="audit-worm",
        region="us-east-1",
        credentials=creds,
        transport=httpx.MockTransport(redirect_handler),
    )
    try:
        assert "super-secret-access-key-value" not in repr(sink)
        assert sink.follow_redirects is False
        with pytest.raises(CheckpointStorageError, match="redirect"):
            sink.list_checkpoints()
    finally:
        sink.close()

    # Transport error & HTTP error body must scrub secrets and SigV4 values.
    def error_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            text=(
                f"Denied key={creds.access_key_id} sec={creds.secret_access_key} "
                f"tok={creds.session_token} auth={request.headers['authorization']}"
            ),
        )

    err_sink = S3ObjectLockSink(
        endpoint_url="http://127.0.0.1:9000",
        bucket="audit-worm",
        region="us-east-1",
        credentials=creds,
        allow_insecure_loopback=True,
        transport=httpx.MockTransport(error_handler),
    )
    try:
        with pytest.raises(CheckpointStorageError) as exc_info:
            err_sink.write(_make_checkpoint(1))
        msg = str(exc_info.value)
        assert "AKIASECRETKEYID123" not in msg
        assert "super-secret-access-key-value" not in msg
        assert "super-secret-session-token" not in msg
        assert "[REDACTED]" in msg
    finally:
        err_sink.close()

    # scrub_secrets helper checks explicit and header patterns.
    scrubbed = scrub_secrets(
        "Credential=AKIA123/20261203/us-east-1/s3/aws4_request, Signature="
        + "a" * 64
        + " x-amz-security-token: tok123",
        secrets=[creds.secret_access_key],
    )
    assert "AKIA123" not in scrubbed
    assert "a" * 64 not in scrubbed
    assert "tok123" not in scrubbed


def test_s3_sink_put_headers_and_fail_closed_head_verification() -> None:
    now = datetime(2026, 12, 3, 12, 0, 0, tzinfo=UTC)
    creds = SigV4Credentials("test-ak", "test-sk")
    seen_requests: list[httpx.Request] = []
    head_headers_override: dict[str, str] = {}
    head_status = [200]
    put_status = [200]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if request.method == "PUT":
            return httpx.Response(put_status[0], headers={"x-amz-version-id": "v1"})
        if request.method == "HEAD":
            base_headers = {
                "x-amz-version-id": "v1",
                "x-amz-object-lock-mode": "COMPLIANCE",
                "x-amz-object-lock-retain-until-date": (now + timedelta(days=365)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
            }
            base_headers.update(head_headers_override)
            return httpx.Response(head_status[0], headers=base_headers)
        raise AssertionError(f"unexpected {request.method}")

    sink = S3ObjectLockSink(
        endpoint_url="https://minio.plant.local:9000",
        bucket="audit-worm",
        region="us-east-1",
        credentials=creds,
        prefix="plant-a/checkpoints",
        object_lock_mode="COMPLIANCE",
        retention_days=365,
        path_style=True,
        transport=httpx.MockTransport(handler),
        clock=lambda: now,
    )
    try:
        cp = _make_checkpoint(1, chain_seq=10, entry_id=10)
        uri = sink.write(cp)
        assert uri == "s3://audit-worm/plant-a/checkpoints/checkpoint-00000001.json"
        assert [r.method for r in seen_requests] == ["PUT", "HEAD"]

        put_req = seen_requests[0]
        assert put_req.url.path == "/audit-worm/plant-a/checkpoints/checkpoint-00000001.json"
        body = cp.to_json_bytes()
        expected_sha256 = hashlib.sha256(body).hexdigest()
        expected_md5 = base64.b64encode(hashlib.md5(body, usedforsecurity=False).digest()).decode(
            "ascii"
        )
        assert put_req.headers["x-amz-content-sha256"] == expected_sha256
        assert put_req.headers["x-amz-content-sha256"] != "UNSIGNED-PAYLOAD"
        assert put_req.headers["content-md5"] == expected_md5
        assert put_req.headers["if-none-match"] == "*"
        assert put_req.headers["x-amz-object-lock-mode"] == "COMPLIANCE"
        assert put_req.headers["x-amz-object-lock-retain-until-date"] == "2027-12-03T12:00:00Z"
        assert "content-md5" in put_req.headers["authorization"]
        assert "if-none-match" in put_req.headers["authorization"]
        assert "x-amz-object-lock-mode" in put_req.headers["authorization"]

        # Fail-closed HeadObject checks:
        head_headers_override["x-amz-object-lock-mode"] = "GOVERNANCE"
        with pytest.raises(CheckpointIntegrityError, match="Object Lock mode"):
            sink.write(cp)
        head_headers_override.clear()

        head_headers_override["x-amz-object-lock-retain-until-date"] = "2026-12-03T11:00:00Z"
        with pytest.raises(CheckpointIntegrityError, match="retain-until"):
            sink.write(cp)
        head_headers_override.clear()

        head_headers_override["x-amz-version-id"] = "v2"
        with pytest.raises(CheckpointIntegrityError, match="version-id"):
            sink.write(cp)
        head_headers_override.clear()

        head_status[0] = 404
        with pytest.raises(CheckpointIntegrityError, match="HeadObject"):
            sink.write(cp)
        head_status[0] = 200

        put_status[0] = 412
        with pytest.raises(CheckpointStorageError, match="412"):
            sink.write(cp)
    finally:
        sink.close()


def test_s3_sink_paginated_list_object_versions_and_version_shadowing_detection() -> None:
    cp1 = _make_checkpoint(1, chain_seq=1, entry_id=1, entry_hash="1" * 64)
    cp2 = _make_checkpoint(
        2,
        chain_seq=2,
        entry_id=2,
        entry_hash="2" * 64,
        prev_checkpoint_sha256=cp1.checkpoint_sha256,
    )
    creds = SigV4Credentials("ak", "sk")
    scenario = ["paginated-ok"]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and "versions" in request.url.params:
            key_marker = request.url.params.get("key-marker")
            if scenario[0] == "paginated-ok":
                if not key_marker:
                    xml = (
                        '<?xml version="1.0" encoding="UTF-8"?>'
                        '<ListVersionsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                        "<IsTruncated>true</IsTruncated>"
                        "<NextKeyMarker>audit/checkpoint-00000001.json</NextKeyMarker>"
                        "<NextVersionIdMarker>v1</NextVersionIdMarker>"
                        "<Version>"
                        "<Key>audit/checkpoint-00000001.json</Key>"
                        "<VersionId>v1</VersionId>"
                        "</Version>"
                        "</ListVersionsResult>"
                    )
                    return httpx.Response(200, text=xml)
                xml = (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<ListVersionsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                    "<IsTruncated>false</IsTruncated>"
                    "<Version>"
                    "<Key>audit/checkpoint-00000002.json</Key>"
                    "<VersionId>v2</VersionId>"
                    "</Version>"
                    "</ListVersionsResult>"
                )
                return httpx.Response(200, text=xml)

            if scenario[0] == "shadowed-across-pages":
                if not key_marker:
                    xml = (
                        "<ListVersionsResult>"
                        "<IsTruncated>true</IsTruncated>"
                        "<NextKeyMarker>audit/checkpoint-00000001.json</NextKeyMarker>"
                        "<NextVersionIdMarker>v1</NextVersionIdMarker>"
                        "<Version><Key>audit/checkpoint-00000001.json</Key>"
                        "<VersionId>v1</VersionId></Version>"
                        "</ListVersionsResult>"
                    )
                    return httpx.Response(200, text=xml)
                xml = (
                    "<ListVersionsResult>"
                    "<IsTruncated>false</IsTruncated>"
                    "<Version><Key>audit/checkpoint-00000001.json</Key>"
                    "<VersionId>v1-shadow</VersionId></Version>"
                    "</ListVersionsResult>"
                )
                return httpx.Response(200, text=xml)

            if scenario[0] == "delete-marker":
                xml = (
                    "<ListVersionsResult>"
                    "<IsTruncated>false</IsTruncated>"
                    "<Version><Key>audit/checkpoint-00000001.json</Key>"
                    "<VersionId>v1</VersionId></Version>"
                    "<DeleteMarker><Key>audit/checkpoint-00000001.json</Key>"
                    "<VersionId>dm1</VersionId></DeleteMarker>"
                    "</ListVersionsResult>"
                )
                return httpx.Response(200, text=xml)

        if request.method == "GET":
            if request.url.path.endswith("checkpoint-00000001.json"):
                assert request.url.params.get("versionId") == "v1"
                return httpx.Response(200, content=cp1.to_json_bytes())
            if request.url.path.endswith("checkpoint-00000002.json"):
                assert request.url.params.get("versionId") == "v2"
                return httpx.Response(200, content=cp2.to_json_bytes())

        raise AssertionError(f"unexpected request {request.method} {request.url}")

    sink = S3ObjectLockSink(
        endpoint_url="https://s3.example.com",
        bucket="audit-worm",
        region="us-east-1",
        credentials=creds,
        prefix="audit",
        transport=httpx.MockTransport(handler),
    )
    try:
        listed = sink.list_checkpoints()
        assert listed == [cp1, cp2]
        assert sink.latest() == cp2

        scenario[0] = "shadowed-across-pages"
        with pytest.raises(CheckpointIntegrityError, match="multiple versions"):
            sink.list_checkpoints()

        scenario[0] = "delete-marker"
        with pytest.raises(CheckpointIntegrityError, match="delete marker"):
            sink.list_checkpoints()
    finally:
        sink.close()


# --- CLI Argument & Env Validation ------------------------------------------------------


def test_cli_audit_validation_and_no_secret_flags(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("TRACEQ_AUDIT_DATABASE_URL", raising=False)
    monkeypatch.delenv("TRACEQ_DATABASE_URL", raising=False)
    monkeypatch.delenv("TRACEQ_S3_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("TRACEQ_S3_SECRET_ACCESS_KEY", raising=False)
    monkeypatch.delenv("TRACEQ_S3_SESSION_TOKEN", raising=False)

    # Missing DB URL -> exit 2
    assert cli_main(["audit", "export-head", "--checkpoint-dir", str(tmp_path)]) == 2
    assert "TRACEQ_AUDIT_DATABASE_URL" in capsys.readouterr().err

    assert cli_main(["audit", "verify"]) == 2
    assert "TRACEQ_AUDIT_DATABASE_URL" in capsys.readouterr().err

    # Missing S3 env credentials -> exit 2 (before even touching DB or right after)
    monkeypatch.setenv("TRACEQ_AUDIT_DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:5432/db")
    assert (
        cli_main(
            [
                "audit",
                "export-head",
                "--s3-bucket",
                "audit-worm",
                "--s3-endpoint",
                "https://s3.example.com",
            ]
        )
        == 2
    )
    assert "TRACEQ_S3_ACCESS_KEY_ID" in capsys.readouterr().err

    # Missing --s3-endpoint when --s3-bucket given -> exit 2
    monkeypatch.setenv("TRACEQ_S3_ACCESS_KEY_ID", "ak")
    monkeypatch.setenv("TRACEQ_S3_SECRET_ACCESS_KEY", "sk")
    assert cli_main(["audit", "verify", "--s3-bucket", "audit-worm"]) == 2
    assert "--s3-endpoint" in capsys.readouterr().err

    # Secret CLI flags must not exist.
    with pytest.raises(SystemExit) as sys_exc:
        cli_main(
            [
                "audit",
                "export-head",
                "--checkpoint-dir",
                str(tmp_path),
                "--s3-secret-key",
                "leak",
            ]
        )
    assert sys_exc.value.code == 2
    # Also ensure json import is used cleanly in case future tests inspect json output.
    assert json.dumps({"ok": True}) == '{"ok": true}'


def test_cli_malformed_db_url_redacts_password_and_endpoint_requires_bucket(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    secret_pw = "SuperSecretDBPass123"
    monkeypatch.setenv(
        "TRACEQ_AUDIT_DATABASE_URL",
        f"postgresql+psycopg://traceq_auditor:{secret_pw}@127.0.0.1:notaport/traceq",
    )
    assert cli_main(["audit", "verify", "--checkpoint-dir", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert secret_pw not in err
    assert "invalid database URL" in err

    monkeypatch.setenv("TRACEQ_AUDIT_DATABASE_URL", "postgresql+psycopg://u:p@127.0.0.1:5432/db")
    assert cli_main(["audit", "verify", "--s3-endpoint", "https://s3.example.com"]) == 2
    assert "--s3-bucket" in capsys.readouterr().err


def test_local_checkpoint_sink_latest_verifies_chain(tmp_path: Path) -> None:
    sink = LocalCheckpointSink(tmp_path)
    cp1 = _make_checkpoint(1, chain_seq=1, entry_hash="1" * 64)
    cp2 = _make_checkpoint(
        2,
        chain_seq=2,
        entry_hash="2" * 64,
        prev_checkpoint_sha256="f" * 64,
    )
    sink.write(cp1)
    # Bypass sink.write validation to plant a corrupted second checkpoint file.
    (tmp_path / "checkpoint-000002.json").write_text(
        json.dumps(cp2.to_dict(), sort_keys=True),
        encoding="utf-8",
    )
    with pytest.raises(CheckpointIntegrityError):
        sink.latest()
