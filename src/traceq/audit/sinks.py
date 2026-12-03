"""Off-DB audit chain head checkpoints, storage sinks, and independent verification (ADR 0007)."""

from __future__ import annotations

import base64
import errno
import hashlib
import json
import os
import re
import stat
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, Protocol, cast
from uuid import uuid4

import httpx
from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from traceq.audit.chain import (
    GENESIS_PREV_HASH,
    HASH_SCHEME_VERSION_V1,
    ChainVerificationResult,
    format_utc_timestamp,
    verify_chain,
)
from traceq.audit.sigv4 import (
    SigV4Credentials,
    format_host_header,
    scrub_secrets,
    sign_sigv4,
    uri_encode,
)

CHECKPOINT_SCHEMA_VERSION = 1
GENESIS_CHECKPOINT_HASH = GENESIS_PREV_HASH
CHECKPOINT_FILENAME_RE = re.compile(r"^checkpoint-([0-9]{8})\.json$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_LOCK_FILENAME = ".checkpoint.lock"
_TEMP_PREFIX = ".tmp-checkpoint-"
_MAX_CHECKPOINT_SEQ = 99_999_999
_MAX_S3_LIST_PAGES = 10_000
_VALID_LOCK_MODES = frozenset({"COMPLIANCE", "GOVERNANCE"})
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

_CHECKPOINT_KEYS = frozenset(
    {
        "schema_version",
        "checkpoint_seq",
        "exported_at",
        "instance_label",
        "chain_seq",
        "entry_id",
        "entry_at",
        "entry_hash",
        "hash_scheme_version",
        "prev_checkpoint_sha256",
        "checkpoint_sha256",
    }
)


class CheckpointError(Exception):
    """Base error for off-DB audit chain head checkpoint operations."""


class CheckpointIntegrityError(CheckpointError):
    """Raised when checkpoint hashes, chaining, Object Lock retention, or DB parity fail."""


class CheckpointStorageError(CheckpointError):
    """Raised on local filesystem or remote S3 checkpoint storage failures."""


def _require_strict_int(value: object, field: str) -> int:
    if type(value) is not int:
        raise CheckpointIntegrityError(f"checkpoint field {field!r} must be an integer")
    return value


def _require_hex64(value: object, field: str) -> str:
    if not isinstance(value, str) or not _HEX64_RE.fullmatch(value):
        raise CheckpointIntegrityError(
            f"checkpoint field {field!r} must be a 64-character lowercase hex digest"
        )
    return value


def _parse_iso_utc(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise CheckpointIntegrityError(f"checkpoint field {field!r} must be an ISO-8601 timestamp")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise CheckpointIntegrityError(
            f"checkpoint field {field!r} has invalid ISO-8601 timestamp: {exc}"
        ) from exc
    if dt.tzinfo is None:
        raise CheckpointIntegrityError(f"checkpoint field {field!r} must be timezone-aware")
    return dt.astimezone(UTC)


def canonical_checkpoint_bytes(payload: Mapping[str, object]) -> bytes:
    """Serialize checkpoint fields deterministically as compact UTF-8 JSON."""
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")


def compute_checkpoint_sha256(payload_without_hash: Mapping[str, object]) -> str:
    """Compute SHA-256 hex digest over all checkpoint fields except ``checkpoint_sha256``."""
    return hashlib.sha256(canonical_checkpoint_bytes(payload_without_hash)).hexdigest()


def checkpoint_filename(seq: int) -> str:
    """Format the zero-padded monotonic checkpoint filename."""
    if seq < 1 or seq > _MAX_CHECKPOINT_SEQ:
        raise CheckpointStorageError(
            f"checkpoint_seq must be between 1 and {_MAX_CHECKPOINT_SEQ}, got {seq}"
        )
    return f"checkpoint-{seq:08d}.json"


@dataclass(frozen=True)
class ChainHeadCheckpoint:
    """Self-verifying, hash-chained snapshot of the Postgres ``audit_trail`` head."""

    schema_version: int
    checkpoint_seq: int
    exported_at: datetime
    instance_label: str
    chain_seq: int
    entry_id: int | None
    entry_at: datetime | None
    entry_hash: str
    hash_scheme_version: int
    prev_checkpoint_sha256: str
    checkpoint_sha256: str

    @staticmethod
    def body_dict(
        *,
        schema_version: int,
        checkpoint_seq: int,
        exported_at: datetime,
        instance_label: str,
        chain_seq: int,
        entry_id: int | None,
        entry_at: datetime | None,
        entry_hash: str,
        hash_scheme_version: int,
        prev_checkpoint_sha256: str,
    ) -> dict[str, object]:
        return {
            "schema_version": schema_version,
            "checkpoint_seq": checkpoint_seq,
            "exported_at": format_utc_timestamp(exported_at),
            "instance_label": instance_label,
            "chain_seq": chain_seq,
            "entry_id": entry_id,
            "entry_at": format_utc_timestamp(entry_at),
            "entry_hash": entry_hash,
            "hash_scheme_version": hash_scheme_version,
            "prev_checkpoint_sha256": prev_checkpoint_sha256,
        }

    @classmethod
    def _validate_invariants(
        cls,
        *,
        schema_version: int,
        checkpoint_seq: int,
        exported_at: datetime,
        instance_label: str,
        chain_seq: int,
        entry_id: int | None,
        entry_at: datetime | None,
        entry_hash: str,
        hash_scheme_version: int,
        prev_checkpoint_sha256: str,
    ) -> None:
        if schema_version != CHECKPOINT_SCHEMA_VERSION:
            raise CheckpointIntegrityError(
                f"unsupported checkpoint schema_version: {schema_version}"
            )
        if checkpoint_seq < 1 or checkpoint_seq > _MAX_CHECKPOINT_SEQ:
            raise CheckpointIntegrityError(f"invalid checkpoint_seq: {checkpoint_seq}")
        if exported_at.tzinfo is None:
            raise CheckpointIntegrityError("exported_at must be timezone-aware")
        if not instance_label.strip():
            raise CheckpointIntegrityError("instance_label must be non-empty")
        if chain_seq < 0:
            raise CheckpointIntegrityError(f"chain_seq must be >= 0, got {chain_seq}")
        if hash_scheme_version != HASH_SCHEME_VERSION_V1:
            raise CheckpointIntegrityError(
                f"unsupported hash_scheme_version: {hash_scheme_version}"
            )
        _require_hex64(entry_hash, "entry_hash")
        _require_hex64(prev_checkpoint_sha256, "prev_checkpoint_sha256")
        if checkpoint_seq == 1 and prev_checkpoint_sha256 != GENESIS_CHECKPOINT_HASH:
            raise CheckpointIntegrityError("checkpoint_seq 1 must link to GENESIS_CHECKPOINT_HASH")
        if chain_seq == 0:
            if entry_id is not None or entry_at is not None or entry_hash != GENESIS_PREV_HASH:
                raise CheckpointIntegrityError(
                    "genesis chain_seq 0 checkpoint must have null entry_id/entry_at and zero hash"
                )
        else:
            if entry_id is None or entry_id < 1:
                raise CheckpointIntegrityError("non-genesis checkpoint must have positive entry_id")
            if entry_at is None or entry_at.tzinfo is None:
                raise CheckpointIntegrityError(
                    "non-genesis checkpoint must have timezone-aware entry_at"
                )

    @classmethod
    def create(
        cls,
        *,
        checkpoint_seq: int,
        exported_at: datetime,
        instance_label: str,
        chain_seq: int,
        entry_id: int | None,
        entry_at: datetime | None,
        entry_hash: str,
        hash_scheme_version: int = HASH_SCHEME_VERSION_V1,
        prev_checkpoint_sha256: str = GENESIS_CHECKPOINT_HASH,
    ) -> ChainHeadCheckpoint:
        """Create and seal a ``ChainHeadCheckpoint`` with its canonical SHA-256."""
        exp_utc = exported_at.astimezone(UTC) if exported_at.tzinfo is not None else exported_at
        ent_utc = (
            entry_at.astimezone(UTC)
            if entry_at is not None and entry_at.tzinfo is not None
            else entry_at
        )
        cls._validate_invariants(
            schema_version=CHECKPOINT_SCHEMA_VERSION,
            checkpoint_seq=checkpoint_seq,
            exported_at=exp_utc,
            instance_label=instance_label,
            chain_seq=chain_seq,
            entry_id=entry_id,
            entry_at=ent_utc,
            entry_hash=entry_hash,
            hash_scheme_version=hash_scheme_version,
            prev_checkpoint_sha256=prev_checkpoint_sha256,
        )
        body = cls.body_dict(
            schema_version=CHECKPOINT_SCHEMA_VERSION,
            checkpoint_seq=checkpoint_seq,
            exported_at=exp_utc,
            instance_label=instance_label,
            chain_seq=chain_seq,
            entry_id=entry_id,
            entry_at=ent_utc,
            entry_hash=entry_hash,
            hash_scheme_version=hash_scheme_version,
            prev_checkpoint_sha256=prev_checkpoint_sha256,
        )
        digest = compute_checkpoint_sha256(body)
        return cls(
            schema_version=CHECKPOINT_SCHEMA_VERSION,
            checkpoint_seq=checkpoint_seq,
            exported_at=exp_utc,
            instance_label=instance_label,
            chain_seq=chain_seq,
            entry_id=entry_id,
            entry_at=ent_utc,
            entry_hash=entry_hash,
            hash_scheme_version=hash_scheme_version,
            prev_checkpoint_sha256=prev_checkpoint_sha256,
            checkpoint_sha256=digest,
        )

    def to_dict(self) -> dict[str, object]:
        """Convert to a JSON-serializable dictionary."""
        out = self.body_dict(
            schema_version=self.schema_version,
            checkpoint_seq=self.checkpoint_seq,
            exported_at=self.exported_at,
            instance_label=self.instance_label,
            chain_seq=self.chain_seq,
            entry_id=self.entry_id,
            entry_at=self.entry_at,
            entry_hash=self.entry_hash,
            hash_scheme_version=self.hash_scheme_version,
            prev_checkpoint_sha256=self.prev_checkpoint_sha256,
        )
        out["checkpoint_sha256"] = self.checkpoint_sha256
        return out

    def to_json_bytes(self) -> bytes:
        """Serialize checkpoint as deterministic UTF-8 JSON bytes."""
        return (
            json.dumps(self.to_dict(), sort_keys=True, indent=2, ensure_ascii=False) + "\n"
        ).encode("utf-8")

    @classmethod
    def from_dict(cls, raw: object) -> ChainHeadCheckpoint:
        """Parse and cryptographically verify a checkpoint dictionary."""
        if not isinstance(raw, dict):
            raise CheckpointIntegrityError("checkpoint JSON root must be an object")
        raw_dict = cast(dict[object, object], raw)
        raw_map: dict[str, object] = {}
        for k, v in raw_dict.items():
            if not isinstance(k, str):
                raise CheckpointIntegrityError("checkpoint JSON keys must be strings")
            raw_map[k] = v
        if frozenset(raw_map) != _CHECKPOINT_KEYS:
            raise CheckpointIntegrityError(
                "checkpoint JSON keys must exactly match schema_version 1"
            )

        schema_version = _require_strict_int(raw_map["schema_version"], "schema_version")
        checkpoint_seq = _require_strict_int(raw_map["checkpoint_seq"], "checkpoint_seq")
        exported_at = _parse_iso_utc(raw_map["exported_at"], "exported_at")
        raw_label = raw_map["instance_label"]
        if not isinstance(raw_label, str):
            raise CheckpointIntegrityError("checkpoint field 'instance_label' must be a string")
        chain_seq = _require_strict_int(raw_map["chain_seq"], "chain_seq")
        raw_entry_id = raw_map["entry_id"]
        entry_id = None if raw_entry_id is None else _require_strict_int(raw_entry_id, "entry_id")
        raw_entry_at = raw_map["entry_at"]
        entry_at = None if raw_entry_at is None else _parse_iso_utc(raw_entry_at, "entry_at")
        entry_hash = _require_hex64(raw_map["entry_hash"], "entry_hash")
        hash_scheme_version = _require_strict_int(
            raw_map["hash_scheme_version"], "hash_scheme_version"
        )
        prev_checkpoint_sha256 = _require_hex64(
            raw_map["prev_checkpoint_sha256"], "prev_checkpoint_sha256"
        )
        checkpoint_sha256 = _require_hex64(raw_map["checkpoint_sha256"], "checkpoint_sha256")

        cls._validate_invariants(
            schema_version=schema_version,
            checkpoint_seq=checkpoint_seq,
            exported_at=exported_at,
            instance_label=raw_label,
            chain_seq=chain_seq,
            entry_id=entry_id,
            entry_at=entry_at,
            entry_hash=entry_hash,
            hash_scheme_version=hash_scheme_version,
            prev_checkpoint_sha256=prev_checkpoint_sha256,
        )
        body = cls.body_dict(
            schema_version=schema_version,
            checkpoint_seq=checkpoint_seq,
            exported_at=exported_at,
            instance_label=raw_label,
            chain_seq=chain_seq,
            entry_id=entry_id,
            entry_at=entry_at,
            entry_hash=entry_hash,
            hash_scheme_version=hash_scheme_version,
            prev_checkpoint_sha256=prev_checkpoint_sha256,
        )
        expected_sha256 = compute_checkpoint_sha256(body)
        if checkpoint_sha256 != expected_sha256:
            raise CheckpointIntegrityError(
                f"checkpoint_sha256 mismatch at checkpoint_seq {checkpoint_seq}"
            )
        return cls(
            schema_version=schema_version,
            checkpoint_seq=checkpoint_seq,
            exported_at=exported_at,
            instance_label=raw_label,
            chain_seq=chain_seq,
            entry_id=entry_id,
            entry_at=entry_at,
            entry_hash=entry_hash,
            hash_scheme_version=hash_scheme_version,
            prev_checkpoint_sha256=prev_checkpoint_sha256,
            checkpoint_sha256=checkpoint_sha256,
        )

    @classmethod
    def from_json_bytes(cls, data: bytes) -> ChainHeadCheckpoint:
        """Decode UTF-8 JSON bytes and verify the checkpoint."""
        try:
            parsed: object = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CheckpointIntegrityError(f"invalid checkpoint JSON: {exc}") from exc
        return cls.from_dict(parsed)


class ChainHeadSink(Protocol):
    """Port for persisting and reading off-DB ``audit_trail`` chain head checkpoints."""

    def latest(self) -> ChainHeadCheckpoint | None:
        """Return the latest checkpoint, or ``None`` if none exist."""
        ...

    def write(self, checkpoint: ChainHeadCheckpoint) -> str:
        """Persist ``checkpoint`` monotonically and return its storage location."""
        ...

    def list_checkpoints(self) -> list[ChainHeadCheckpoint]:
        """Return all stored checkpoints ordered by ``checkpoint_seq`` ascending."""
        ...


def verify_checkpoint_chain(checkpoints: Sequence[ChainHeadCheckpoint]) -> None:
    """Verify gapless ``checkpoint_seq``, hash chaining, and monotonic ``chain_seq``."""
    expected_seq = 1
    expected_prev = GENESIS_CHECKPOINT_HASH
    prev_cp: ChainHeadCheckpoint | None = None

    for cp in checkpoints:
        if cp.checkpoint_seq != expected_seq:
            raise CheckpointIntegrityError(
                f"checkpoint_seq gap: expected {expected_seq}, got {cp.checkpoint_seq}"
            )
        if cp.prev_checkpoint_sha256 != expected_prev:
            raise CheckpointIntegrityError(
                f"prev_checkpoint_sha256 mismatch at checkpoint_seq {cp.checkpoint_seq}"
            )
        expected_digest = compute_checkpoint_sha256(
            ChainHeadCheckpoint.body_dict(
                schema_version=cp.schema_version,
                checkpoint_seq=cp.checkpoint_seq,
                exported_at=cp.exported_at,
                instance_label=cp.instance_label,
                chain_seq=cp.chain_seq,
                entry_id=cp.entry_id,
                entry_at=cp.entry_at,
                entry_hash=cp.entry_hash,
                hash_scheme_version=cp.hash_scheme_version,
                prev_checkpoint_sha256=cp.prev_checkpoint_sha256,
            )
        )
        if cp.checkpoint_sha256 != expected_digest:
            raise CheckpointIntegrityError(
                f"checkpoint_sha256 mismatch at checkpoint_seq {cp.checkpoint_seq}"
            )
        if prev_cp is not None:
            if cp.chain_seq < prev_cp.chain_seq:
                raise CheckpointIntegrityError(
                    f"checkpoint chain_seq regressed from {prev_cp.chain_seq} to {cp.chain_seq}"
                )
            if cp.chain_seq == prev_cp.chain_seq and (
                cp.entry_hash != prev_cp.entry_hash or cp.entry_id != prev_cp.entry_id
            ):
                raise CheckpointIntegrityError(
                    f"checkpoint entry_hash mismatch for chain_seq {cp.chain_seq}"
                )
        expected_seq += 1
        expected_prev = cp.checkpoint_sha256
        prev_cp = cp


class LocalCheckpointSink:
    """Local filesystem checkpoint sink for development, CI, and offline verification.

    Note:
        This sink provides local/dev/non-WORM storage only. Read-only file permissions and
        exclusive OS locking protect against accidental corruption, NOT against an administrator
        or root user modifying or deleting local files. Use ``S3ObjectLockSink`` in WORM
        ``COMPLIANCE`` mode for tamper-resistant off-DB retention in plant/production deployments.
    """

    def __init__(self, directory: Path, *, lock_timeout_seconds: float = 10.0) -> None:
        if ".." in directory.parts:
            raise CheckpointStorageError(
                f"refusing checkpoint directory containing path traversal '..': {directory}"
            )
        if directory.is_symlink():
            raise CheckpointStorageError(f"refusing symlinked checkpoint directory: {directory}")
        if directory.exists() and not directory.is_dir():
            raise CheckpointStorageError(
                f"checkpoint path exists and is not a directory: {directory}"
            )
        if lock_timeout_seconds <= 0:
            raise ValueError("lock_timeout_seconds must be positive")
        self._dir = directory
        self._lock_timeout = lock_timeout_seconds

    @property
    def directory(self) -> Path:
        return self._dir

    def _validate_directory(self) -> None:
        if self._dir.is_symlink():
            raise CheckpointStorageError(f"refusing symlinked checkpoint directory: {self._dir}")
        if self._dir.exists() and not self._dir.is_dir():
            raise CheckpointStorageError(
                f"checkpoint path exists and is not a directory: {self._dir}"
            )

    def _safe_child(self, filename: str) -> Path:
        if (
            not filename
            or "/" in filename
            or "\\" in filename
            or ".." in filename
            or "\x00" in filename
        ):
            raise CheckpointStorageError(f"invalid checkpoint child filename: {filename!r}")
        resolved_dir = self._dir.resolve()
        child = self._dir / filename
        if child.is_symlink():
            raise CheckpointStorageError(f"refusing symlink inside checkpoint directory: {child}")
        if child.resolve(strict=False).parent != resolved_dir:
            raise CheckpointStorageError(
                f"refusing path traversal outside checkpoint directory: {child}"
            )
        return child

    @contextmanager
    def _acquire_lock(self) -> Generator[None]:
        self._validate_directory()
        self._dir.mkdir(parents=True, exist_ok=True)
        self._validate_directory()
        lock_path = self._safe_child(_LOCK_FILENAME)
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | nofollow, 0o600)
        except OSError as exc:
            raise CheckpointStorageError(f"cannot open checkpoint lock file: {exc}") from exc

        deadline = time.monotonic() + self._lock_timeout
        locked = False
        try:
            while True:
                try:
                    if sys.platform == "win32":
                        import msvcrt

                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                        raise CheckpointStorageError(
                            f"failed to acquire checkpoint lock: {exc}"
                        ) from exc
                    if time.monotonic() >= deadline:
                        raise CheckpointStorageError(
                            "timed out acquiring exclusive local checkpoint lock"
                        ) from exc
                    time.sleep(0.02)
            yield
        finally:
            try:
                if locked:
                    if sys.platform == "win32":
                        import msvcrt

                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def _read_regular_file(self, path: Path) -> bytes:
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, os.O_RDONLY | nofollow)
        except OSError as exc:
            raise CheckpointStorageError(f"cannot read checkpoint file {path.name}: {exc}") from exc
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode):
                raise CheckpointStorageError(f"checkpoint entry is not a regular file: {path.name}")
            chunks: list[bytes] = []
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                chunks.append(chunk)
            return b"".join(chunks)
        finally:
            os.close(fd)

    def _scan_checkpoints_unlocked(self) -> list[ChainHeadCheckpoint]:
        self._validate_directory()
        if not self._dir.exists():
            return []
        resolved_dir = self._dir.resolve()
        checkpoints: list[ChainHeadCheckpoint] = []

        for entry in sorted(self._dir.iterdir(), key=lambda p: p.name):
            if entry.is_symlink():
                raise CheckpointStorageError(
                    f"refusing symlink inside checkpoint directory: {entry}"
                )
            if entry.resolve(strict=False).parent != resolved_dir:
                raise CheckpointStorageError(f"refusing path outside checkpoint directory: {entry}")
            name = entry.name
            if name == _LOCK_FILENAME or name.startswith(_TEMP_PREFIX):
                continue
            if name.startswith("checkpoint-") and name.endswith(".json"):
                match = CHECKPOINT_FILENAME_RE.match(name)
                if match is None:
                    raise CheckpointIntegrityError(f"unexpected checkpoint filename: {name}")
                file_seq = int(match.group(1))
                cp = ChainHeadCheckpoint.from_json_bytes(self._read_regular_file(entry))
                if cp.checkpoint_seq != file_seq:
                    raise CheckpointIntegrityError(
                        f"filename {name} does not match checkpoint_seq {cp.checkpoint_seq}"
                    )
                checkpoints.append(cp)

        checkpoints.sort(key=lambda c: c.checkpoint_seq)
        return checkpoints

    def list_checkpoints(self) -> list[ChainHeadCheckpoint]:
        """List all checkpoints in the directory ordered by ``checkpoint_seq``."""
        self._validate_directory()
        if not self._dir.exists():
            return []
        with self._acquire_lock():
            return self._scan_checkpoints_unlocked()

    def latest(self) -> ChainHeadCheckpoint | None:
        """Return the latest verified checkpoint, or ``None`` if the directory has none."""
        items = self.list_checkpoints()
        if not items:
            return None
        verify_checkpoint_chain(items)
        return items[-1]

    def write(self, checkpoint: ChainHeadCheckpoint) -> str:
        """Write ``checkpoint`` atomically via temp file + ``fsync`` + read-only chmod."""
        with self._acquire_lock():
            existing = self._scan_checkpoints_unlocked()
            verify_checkpoint_chain(existing)

            expected_seq = existing[-1].checkpoint_seq + 1 if existing else 1
            expected_prev = existing[-1].checkpoint_sha256 if existing else GENESIS_CHECKPOINT_HASH
            if checkpoint.checkpoint_seq != expected_seq:
                raise CheckpointIntegrityError(
                    f"expected next checkpoint_seq {expected_seq}, got {checkpoint.checkpoint_seq}"
                )
            if checkpoint.prev_checkpoint_sha256 != expected_prev:
                raise CheckpointIntegrityError(
                    "checkpoint prev_checkpoint_sha256 does not match local head"
                )

            target = self._safe_child(checkpoint_filename(checkpoint.checkpoint_seq))
            if target.exists():
                raise CheckpointStorageError(f"checkpoint file already exists: {target.name}")

            tmp_name = f"{_TEMP_PREFIX}{checkpoint.checkpoint_seq:08d}-{uuid4().hex}.json"
            tmp_path = self._safe_child(tmp_name)
            payload = checkpoint.to_json_bytes()
            nofollow = getattr(os, "O_NOFOLLOW", 0)

            fd = os.open(
                tmp_path,
                os.O_CREAT | os.O_EXCL | os.O_WRONLY | nofollow,
                0o600,
            )
            try:
                view = memoryview(payload)
                written = 0
                while written < len(payload):
                    written += os.write(fd, view[written:])
                os.fsync(fd)
            except BaseException:
                os.close(fd)
                if tmp_path.exists():
                    tmp_path.unlink()
                raise
            os.close(fd)

            try:
                os.replace(tmp_path, target)
                ro_mode = stat.S_IREAD if sys.platform == "win32" else 0o444
                os.chmod(target, ro_mode)
                if sys.platform != "win32":
                    dir_fd = os.open(self._dir, os.O_RDONLY)
                    try:
                        os.fsync(dir_fd)
                    finally:
                        os.close(dir_fd)
            except BaseException:
                if tmp_path.exists():
                    tmp_path.unlink()
                raise
            return str(target)


class S3ObjectLockSink:
    """S3-compatible Object Lock WORM checkpoint sink over ``httpx`` + AWS SigV4 (no ``boto3``)."""

    def __init__(
        self,
        *,
        endpoint_url: str,
        bucket: str,
        region: str,
        credentials: SigV4Credentials,
        prefix: str = "",
        object_lock_mode: Literal["COMPLIANCE", "GOVERNANCE"] = "COMPLIANCE",
        retention_days: int = 365,
        path_style: bool = True,
        allow_insecure_loopback: bool = False,
        timeout_seconds: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        parsed = urllib.parse.urlsplit(endpoint_url.strip())
        if parsed.username is not None or parsed.password is not None:
            raise CheckpointStorageError("endpoint_url must not contain embedded credentials")
        if parsed.query or parsed.fragment:
            raise CheckpointStorageError("endpoint_url must not include query or fragment")
        scheme = parsed.scheme.lower()
        hostname = (parsed.hostname or "").lower()
        if not hostname:
            raise CheckpointStorageError("endpoint_url must specify a hostname")
        if scheme == "http":
            if not allow_insecure_loopback:
                raise CheckpointStorageError(
                    "S3 endpoint_url must use https:// "
                    "(pass allow_insecure_loopback=True only for local loopback tests)"
                )
            if hostname not in _LOOPBACK_HOSTS:
                raise CheckpointStorageError(
                    f"insecure http:// is permitted only for loopback hosts, got {hostname!r}"
                )
        elif scheme != "https":
            raise CheckpointStorageError(f"unsupported S3 endpoint scheme: {scheme!r}")

        clean_bucket = bucket.strip()
        if (
            not clean_bucket
            or "/" in clean_bucket
            or "\\" in clean_bucket
            or ".." in clean_bucket
            or any(ch.isspace() for ch in clean_bucket)
        ):
            raise CheckpointStorageError(f"invalid S3 bucket name: {bucket!r}")
        clean_region = region.strip()
        if not clean_region:
            raise CheckpointStorageError("S3 region must be non-empty")

        clean_prefix = prefix.strip().strip("/")
        if "\\" in clean_prefix or ".." in clean_prefix.split("/") or "//" in clean_prefix:
            raise CheckpointStorageError(f"invalid S3 prefix: {prefix!r}")
        if object_lock_mode not in _VALID_LOCK_MODES:
            raise CheckpointStorageError(
                f"object_lock_mode must be COMPLIANCE or GOVERNANCE, got {object_lock_mode!r}"
            )
        if retention_days < 1:
            raise CheckpointStorageError("retention_days must be at least 1")
        if timeout_seconds <= 0:
            raise CheckpointStorageError("timeout_seconds must be positive")

        base_path = parsed.path.rstrip("/")
        if not path_style and base_path:
            raise CheckpointStorageError(
                "virtual-hosted S3 addressing does not support a path prefix in endpoint_url"
            )

        self._scheme = scheme
        self._hostname = hostname
        self._port = parsed.port
        self._netloc = parsed.netloc
        self._base_path = base_path
        self._bucket = clean_bucket
        self._region = clean_region
        self._credentials = credentials
        self._prefix = clean_prefix
        self._object_lock_mode: Literal["COMPLIANCE", "GOVERNANCE"] = object_lock_mode
        self._retention_days = retention_days
        self._path_style = path_style
        self._clock = clock or (lambda: datetime.now(UTC))
        self._client = httpx.Client(
            follow_redirects=False,
            timeout=timeout_seconds,
            transport=transport,
        )

    def __repr__(self) -> str:
        return (
            f"S3ObjectLockSink(endpoint={self._scheme}://{self._netloc}{self._base_path!r}, "
            f"bucket={self._bucket!r}, prefix={self._prefix!r}, region={self._region!r}, "
            f"object_lock_mode={self._object_lock_mode!r})"
        )

    @property
    def follow_redirects(self) -> bool:
        return self._client.follow_redirects

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> S3ObjectLockSink:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _secrets(self) -> tuple[str | None, ...]:
        return (
            self._credentials.access_key_id,
            self._credentials.secret_access_key,
            self._credentials.session_token,
        )

    def _object_key(self, filename: str) -> str:
        if self._prefix:
            return f"{self._prefix}/{filename}"
        return filename

    def _build_url_and_uri(self, key: str | None) -> tuple[str, str, str]:
        if self._path_style:
            raw_path = (
                f"{self._base_path}/{self._bucket}"
                if key is None
                else f"{self._base_path}/{self._bucket}/{key}"
            )
            canonical_uri = uri_encode(raw_path, encode_slash=False)
            host_header = format_host_header(self._scheme, self._hostname, self._port)
            url = f"{self._scheme}://{self._netloc}{canonical_uri}"
            return url, canonical_uri, host_header

        raw_path = "/" if key is None else f"/{key}"
        canonical_uri = uri_encode(raw_path, encode_slash=False)
        vhost = f"{self._bucket}.{self._hostname}"
        host_header = format_host_header(self._scheme, vhost, self._port)
        netloc = host_header if self._port is not None else f"{self._bucket}.{self._netloc}"
        url = f"{self._scheme}://{netloc}{canonical_uri}"
        return url, canonical_uri, host_header

    def _send(
        self,
        method: str,
        key: str | None,
        *,
        query_params: Sequence[tuple[str, str]] = (),
        headers: Mapping[str, str] | None = None,
        payload: bytes = b"",
    ) -> httpx.Response:
        url, canonical_uri, host_header = self._build_url_and_uri(key)
        now = self._clock()
        signed = sign_sigv4(
            method=method,
            canonical_uri=canonical_uri,
            query_params=query_params,
            host=host_header,
            headers=dict(headers) if headers else {},
            payload=payload,
            credentials=self._credentials,
            region=self._region,
            service="s3",
            timestamp=now,
            include_content_sha256_header=True,
        )
        req_headers = dict(signed.headers)
        req_headers.pop("host", None)

        if query_params:
            qs = "&".join(
                f"{uri_encode(k, encode_slash=True)}={uri_encode(v, encode_slash=True)}"
                if v != ""
                else uri_encode(k, encode_slash=True)
                for k, v in query_params
            )
            full_url = f"{url}?{qs}"
        else:
            full_url = url

        try:
            response = self._client.request(
                method=method,
                url=full_url,
                headers=req_headers,
                content=payload if payload else None,
            )
        except httpx.HTTPError as exc:
            raise CheckpointStorageError(
                f"S3 {method} request failed: {scrub_secrets(str(exc), self._secrets())}"
            ) from exc

        if 300 <= response.status_code < 400:
            raise CheckpointStorageError(
                f"S3 {method} refused HTTP redirect ({response.status_code})"
            )
        return response

    def _verify_head_object_retention(
        self,
        key: str,
        *,
        expected_retain_until: datetime,
        put_version_id: str | None,
        now_utc: datetime,
    ) -> None:
        head = self._send("HEAD", key)
        if head.status_code != 200:
            body_preview = scrub_secrets(head.text[:300], self._secrets())
            raise CheckpointIntegrityError(
                f"HeadObject failed after PutObject for {key} "
                f"(status {head.status_code}): {body_preview}"
            )
        head_version_id = head.headers.get("x-amz-version-id")
        if (
            put_version_id is not None
            and head_version_id is not None
            and put_version_id != head_version_id
        ):
            raise CheckpointIntegrityError(
                f"HeadObject version-id mismatch for {key}: "
                f"expected {put_version_id!r}, got {head_version_id!r}"
            )

        mode = (head.headers.get("x-amz-object-lock-mode") or "").strip().upper()
        if mode != self._object_lock_mode:
            raise CheckpointIntegrityError(
                f"HeadObject Object Lock mode mismatch for {key}: "
                f"expected {self._object_lock_mode!r}, got {mode!r}"
            )

        raw_retain = head.headers.get("x-amz-object-lock-retain-until-date")
        if not raw_retain:
            raise CheckpointIntegrityError(
                f"HeadObject missing x-amz-object-lock-retain-until-date for {key}"
            )
        retain_dt = _parse_iso_utc(raw_retain.strip(), "x-amz-object-lock-retain-until-date")
        if retain_dt <= now_utc or retain_dt < (expected_retain_until - timedelta(seconds=5)):
            raise CheckpointIntegrityError(
                f"HeadObject retain-until date for {key} is inactive or shorter than requested: "
                f"{retain_dt.isoformat()}"
            )

    def write(self, checkpoint: ChainHeadCheckpoint) -> str:
        """Upload ``checkpoint`` with Content-MD5, ``If-None-Match: *``, and Object Lock."""
        key = self._object_key(checkpoint_filename(checkpoint.checkpoint_seq))
        body = checkpoint.to_json_bytes()
        content_md5 = base64.b64encode(hashlib.md5(body, usedforsecurity=False).digest()).decode(
            "ascii"
        )
        now_utc = self._clock().astimezone(UTC)
        retain_until = now_utc + timedelta(days=self._retention_days)
        retain_str = retain_until.strftime("%Y-%m-%dT%H:%M:%SZ")

        put_headers = {
            "content-type": "application/json",
            "content-md5": content_md5,
            "if-none-match": "*",
            "x-amz-object-lock-mode": self._object_lock_mode,
            "x-amz-object-lock-retain-until-date": retain_str,
        }
        response = self._send("PUT", key, headers=put_headers, payload=body)
        if response.status_code not in (200, 201):
            detail = scrub_secrets(response.text[:300], self._secrets())
            raise CheckpointStorageError(
                f"S3 PutObject failed for {key} (status {response.status_code}): {detail}"
            )

        put_version_id = response.headers.get("x-amz-version-id")
        self._verify_head_object_retention(
            key,
            expected_retain_until=retain_until,
            put_version_id=put_version_id,
            now_utc=now_utc,
        )
        return f"s3://{self._bucket}/{key}"

    def _matches_prefix(self, key: str) -> str | None:
        if self._prefix:
            expected_prefix = f"{self._prefix}/"
            if key.startswith(expected_prefix):
                return key[len(expected_prefix) :]
            if key == self._prefix:
                return ""
            return None
        if key.startswith("checkpoint-"):
            return key
        return None

    def list_checkpoints(self) -> list[ChainHeadCheckpoint]:
        """List checkpoints via paginated ``ListObjectVersions`` with single-version WORM."""
        versions_by_key: dict[str, list[str | None]] = {}
        key_marker: str | None = None
        version_id_marker: str | None = None

        for _ in range(_MAX_S3_LIST_PAGES):
            params: list[tuple[str, str]] = [("versions", "")]
            if self._prefix:
                params.append(("prefix", f"{self._prefix}/"))
            if key_marker is not None:
                params.append(("key-marker", key_marker))
            if version_id_marker is not None:
                params.append(("version-id-marker", version_id_marker))

            resp = self._send("GET", None, query_params=params)
            if resp.status_code != 200:
                detail = scrub_secrets(resp.text[:300], self._secrets())
                raise CheckpointStorageError(
                    f"S3 ListObjectVersions failed (status {resp.status_code}): {detail}"
                )

            try:
                root = ET.fromstring(resp.text)
            except ET.ParseError as exc:
                raise CheckpointStorageError(
                    f"invalid XML in S3 ListObjectVersions response: {exc}"
                ) from exc

            is_truncated = False
            next_key_marker: str | None = None
            next_version_id_marker: str | None = None

            for child in root:
                tag = child.tag.rsplit("}", 1)[-1]
                if tag == "IsTruncated":
                    is_truncated = (child.text or "").strip().lower() == "true"
                elif tag == "NextKeyMarker":
                    next_key_marker = (child.text or "").strip() or None
                elif tag == "NextVersionIdMarker":
                    next_version_id_marker = (child.text or "").strip() or None
                elif tag == "DeleteMarker":
                    dm_key = _xml_child_text(child, "Key")
                    if dm_key is not None and self._matches_prefix(dm_key) is not None:
                        raise CheckpointIntegrityError(
                            f"S3 delete marker detected for checkpoint key {dm_key!r}"
                        )
                elif tag == "Version":
                    v_key = _xml_child_text(child, "Key")
                    if v_key is None:
                        continue
                    rel = self._matches_prefix(v_key)
                    if rel is None:
                        continue
                    if CHECKPOINT_FILENAME_RE.match(rel) is None:
                        raise CheckpointIntegrityError(
                            f"unexpected object key under checkpoint prefix: {v_key!r}"
                        )
                    v_id = _xml_child_text(child, "VersionId")
                    bucket_versions = versions_by_key.setdefault(v_key, [])
                    bucket_versions.append(v_id)
                    if len(bucket_versions) > 1:
                        raise CheckpointIntegrityError(
                            f"S3 version-shadowing detected: multiple versions exist for {v_key!r}"
                        )

            if not is_truncated:
                break
            if next_key_marker is None or (next_key_marker, next_version_id_marker) == (
                key_marker,
                version_id_marker,
            ):
                raise CheckpointStorageError(
                    "S3 ListObjectVersions truncated without advancing markers"
                )
            key_marker = next_key_marker
            version_id_marker = next_version_id_marker
        else:
            raise CheckpointStorageError("S3 ListObjectVersions exceeded pagination limit")

        ordered_items: list[tuple[int, str, str | None]] = []
        for full_key, version_ids in versions_by_key.items():
            rel = self._matches_prefix(full_key)
            assert rel is not None
            match = CHECKPOINT_FILENAME_RE.match(rel)
            assert match is not None
            ordered_items.append((int(match.group(1)), full_key, version_ids[0]))
        ordered_items.sort(key=lambda item: item[0])

        checkpoints: list[ChainHeadCheckpoint] = []
        for expected_seq, full_key, version_id in ordered_items:
            get_params: list[tuple[str, str]] = []
            if version_id is not None and version_id != "null":
                get_params.append(("versionId", version_id))
            obj_resp = self._send("GET", full_key, query_params=get_params)
            if obj_resp.status_code != 200:
                detail = scrub_secrets(obj_resp.text[:300], self._secrets())
                raise CheckpointStorageError(
                    f"S3 GetObject failed for {full_key} (status {obj_resp.status_code}): {detail}"
                )
            cp = ChainHeadCheckpoint.from_json_bytes(obj_resp.content)
            if cp.checkpoint_seq != expected_seq:
                raise CheckpointIntegrityError(
                    f"S3 key {full_key!r} does not match checkpoint_seq {cp.checkpoint_seq}"
                )
            checkpoints.append(cp)

        return checkpoints

    def latest(self) -> ChainHeadCheckpoint | None:
        """Verify checkpoint chain and return the latest checkpoint, or ``None``."""
        items = self.list_checkpoints()
        verify_checkpoint_chain(items)
        return items[-1] if items else None


def _xml_child_text(parent: ET.Element, child_name: str) -> str | None:
    for elem in parent:
        if elem.tag.rsplit("}", 1)[-1] == child_name:
            return (elem.text or "").strip() or None
    return None


@dataclass(frozen=True)
class ChainHeadSnapshot:
    """Head state of ``public.audit_trail`` read in ``REPEATABLE READ READ ONLY``."""

    chain_seq: int
    entry_id: int | None
    entry_at: datetime | None
    entry_hash: str
    hash_scheme_version: int


@dataclass(frozen=True)
class ExportHeadResult:
    """Outcome of ``export_chain_head``."""

    exported: bool
    skipped_reason: str | None
    checkpoint: ChainHeadCheckpoint | None
    location: str | None


@dataclass(frozen=True)
class FullVerificationResult:
    """Combined outcome of in-DB chain verification and off-DB checkpoint verification."""

    valid: bool
    db_result: ChainVerificationResult
    off_db_checked: bool
    checkpoints_checked: int
    max_checkpoint_seq: int | None
    max_checkpoint_chain_seq: int | None
    failure_reason: str | None


_READ_HEAD_SQL = text(
    """
    SELECT id, at, chain_seq, entry_hash, hash_scheme_version
    FROM public.audit_trail
    ORDER BY chain_seq DESC
    LIMIT 1
    """
)

_FETCH_ANCHORS_SQL = text(
    """
    SELECT id, at, chain_seq, entry_hash, hash_scheme_version
    FROM public.audit_trail
    WHERE chain_seq IN :seqs
    ORDER BY chain_seq ASC
    """
).bindparams(bindparam("seqs", expanding=True))


def _begin_repeatable_read_only(
    session: Session, *, statement_timeout_ms: int | None = None
) -> None:
    if statement_timeout_ms is not None and statement_timeout_ms <= 0:
        raise ValueError("statement_timeout_ms must be positive")
    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
    if statement_timeout_ms is not None:
        session.execute(
            text("SELECT pg_catalog.set_config('statement_timeout', :timeout, true)"),
            {"timeout": str(statement_timeout_ms)},
        )


def read_chain_head(
    session: Session, *, statement_timeout_ms: int | None = None
) -> ChainHeadSnapshot:
    """Read the current ``public.audit_trail`` head inside ``REPEATABLE READ READ ONLY``."""
    _begin_repeatable_read_only(session, statement_timeout_ms=statement_timeout_ms)
    row = session.execute(_READ_HEAD_SQL).mappings().first()
    if row is None:
        return ChainHeadSnapshot(
            chain_seq=0,
            entry_id=None,
            entry_at=None,
            entry_hash=GENESIS_PREV_HASH,
            hash_scheme_version=HASH_SCHEME_VERSION_V1,
        )
    return ChainHeadSnapshot(
        chain_seq=int(row["chain_seq"]),
        entry_id=int(row["id"]),
        entry_at=row["at"],
        entry_hash=str(row["entry_hash"]),
        hash_scheme_version=int(row["hash_scheme_version"]),
    )


def export_chain_head(
    session: Session,
    sink: ChainHeadSink,
    *,
    instance_label: str = "default",
    force: bool = False,
    now: datetime | None = None,
    statement_timeout_ms: int | None = None,
) -> ExportHeadResult:
    """Export the DB ``audit_trail`` head to ``sink`` unless ``chain_seq`` is unchanged."""
    head = read_chain_head(session, statement_timeout_ms=statement_timeout_ms)
    existing = sink.list_checkpoints()
    verify_checkpoint_chain(existing)
    latest = existing[-1] if existing else None

    if latest is not None:
        if latest.chain_seq > head.chain_seq:
            raise CheckpointIntegrityError(
                f"database rollback detected: off-DB checkpoint chain_seq {latest.chain_seq} "
                f"exceeds DB head chain_seq {head.chain_seq}"
            )
        if latest.chain_seq == head.chain_seq and (
            latest.entry_hash != head.entry_hash or latest.entry_id != head.entry_id
        ):
            raise CheckpointIntegrityError(
                f"chain divergence at chain_seq {head.chain_seq}: "
                "off-DB checkpoint hash does not match DB head"
            )

    if not force:
        if head.chain_seq == 0 and latest is None:
            return ExportHeadResult(
                exported=False,
                skipped_reason=(
                    "audit_trail is empty (chain_seq 0); use --force to export genesis checkpoint"
                ),
                checkpoint=None,
                location=None,
            )
        if latest is not None and head.chain_seq == latest.chain_seq:
            return ExportHeadResult(
                exported=False,
                skipped_reason=(
                    f"chain_seq {head.chain_seq} already exported; use --force to export anyway"
                ),
                checkpoint=latest,
                location=None,
            )

    next_seq = latest.checkpoint_seq + 1 if latest is not None else 1
    prev_sha = latest.checkpoint_sha256 if latest is not None else GENESIS_CHECKPOINT_HASH
    checkpoint = ChainHeadCheckpoint.create(
        checkpoint_seq=next_seq,
        exported_at=datetime.now(UTC) if now is None else now,
        instance_label=instance_label,
        chain_seq=head.chain_seq,
        entry_id=head.entry_id,
        entry_at=head.entry_at,
        entry_hash=head.entry_hash,
        hash_scheme_version=head.hash_scheme_version,
        prev_checkpoint_sha256=prev_sha,
    )
    location = sink.write(checkpoint)
    return ExportHeadResult(
        exported=True,
        skipped_reason=None,
        checkpoint=checkpoint,
        location=location,
    )


def verify_chain_with_checkpoints(
    session: Session,
    sink: ChainHeadSink | None = None,
    *,
    batch_size: int = 1000,
    statement_timeout_ms: int | None = None,
) -> FullVerificationResult:
    """Verify the in-DB ``audit_trail`` chain and optionally cross-check off-DB checkpoints."""
    db_result = verify_chain(
        session,
        batch_size=batch_size,
        statement_timeout_ms=statement_timeout_ms,
    )
    if not db_result.valid:
        return FullVerificationResult(
            valid=False,
            db_result=db_result,
            off_db_checked=False,
            checkpoints_checked=0,
            max_checkpoint_seq=None,
            max_checkpoint_chain_seq=None,
            failure_reason=db_result.failure_reason,
        )

    if sink is None:
        return FullVerificationResult(
            valid=True,
            db_result=db_result,
            off_db_checked=False,
            checkpoints_checked=0,
            max_checkpoint_seq=None,
            max_checkpoint_chain_seq=None,
            failure_reason=None,
        )

    try:
        checkpoints = sink.list_checkpoints()
        verify_checkpoint_chain(checkpoints)
    except CheckpointError as exc:
        return FullVerificationResult(
            valid=False,
            db_result=db_result,
            off_db_checked=True,
            checkpoints_checked=0,
            max_checkpoint_seq=None,
            max_checkpoint_chain_seq=None,
            failure_reason=str(exc),
        )

    if not checkpoints:
        return FullVerificationResult(
            valid=False,
            db_result=db_result,
            off_db_checked=True,
            checkpoints_checked=0,
            max_checkpoint_seq=None,
            max_checkpoint_chain_seq=None,
            failure_reason="no checkpoints found in off-DB checkpoint store",
        )

    max_cp = checkpoints[-1]
    max_cp_chain_seq = max(cp.chain_seq for cp in checkpoints)
    if max_cp_chain_seq > db_result.head_chain_seq:
        return FullVerificationResult(
            valid=False,
            db_result=db_result,
            off_db_checked=True,
            checkpoints_checked=len(checkpoints),
            max_checkpoint_seq=max_cp.checkpoint_seq,
            max_checkpoint_chain_seq=max_cp_chain_seq,
            failure_reason=(
                f"database rollback detected: max checkpoint chain_seq {max_cp_chain_seq} "
                f"> DB head chain_seq {db_result.head_chain_seq}"
            ),
        )

    needed_seqs = sorted({cp.chain_seq for cp in checkpoints if cp.chain_seq > 0})
    db_rows_by_seq: dict[int, tuple[int, str, str, int]] = {}
    for offset in range(0, len(needed_seqs), 1000):
        chunk = needed_seqs[offset : offset + 1000]
        rows = session.execute(_FETCH_ANCHORS_SQL, {"seqs": chunk}).mappings().all()
        for row in rows:
            seq = int(row["chain_seq"])
            at_iso = format_utc_timestamp(row["at"])
            assert at_iso is not None
            db_rows_by_seq[seq] = (
                int(row["id"]),
                at_iso,
                str(row["entry_hash"]),
                int(row["hash_scheme_version"]),
            )

    for cp in checkpoints:
        if cp.chain_seq == 0:
            if cp.entry_id is not None or cp.entry_hash != GENESIS_PREV_HASH:
                return FullVerificationResult(
                    valid=False,
                    db_result=db_result,
                    off_db_checked=True,
                    checkpoints_checked=len(checkpoints),
                    max_checkpoint_seq=max_cp.checkpoint_seq,
                    max_checkpoint_chain_seq=max_cp_chain_seq,
                    failure_reason=(
                        f"invalid genesis checkpoint at checkpoint_seq {cp.checkpoint_seq}"
                    ),
                )
            continue

        db_row = db_rows_by_seq.get(cp.chain_seq)
        if db_row is None:
            return FullVerificationResult(
                valid=False,
                db_result=db_result,
                off_db_checked=True,
                checkpoints_checked=len(checkpoints),
                max_checkpoint_seq=max_cp.checkpoint_seq,
                max_checkpoint_chain_seq=max_cp_chain_seq,
                failure_reason=(
                    f"checkpoint {cp.checkpoint_seq} references missing DB chain_seq {cp.chain_seq}"
                ),
            )
        db_id, db_at_iso, db_hash, db_scheme = db_row
        cp_at_iso = format_utc_timestamp(cp.entry_at)
        if (
            cp.entry_id != db_id
            or cp_at_iso != db_at_iso
            or cp.entry_hash != db_hash
            or cp.hash_scheme_version != db_scheme
        ):
            return FullVerificationResult(
                valid=False,
                db_result=db_result,
                off_db_checked=True,
                checkpoints_checked=len(checkpoints),
                max_checkpoint_seq=max_cp.checkpoint_seq,
                max_checkpoint_chain_seq=max_cp_chain_seq,
                failure_reason=(
                    f"checkpoint {cp.checkpoint_seq} mismatch at chain_seq {cp.chain_seq}: "
                    f"checkpoint entry_hash {cp.entry_hash} != DB entry_hash {db_hash}"
                ),
            )

    return FullVerificationResult(
        valid=True,
        db_result=db_result,
        off_db_checked=True,
        checkpoints_checked=len(checkpoints),
        max_checkpoint_seq=max_cp.checkpoint_seq,
        max_checkpoint_chain_seq=max_cp_chain_seq,
        failure_reason=None,
    )
