"""Lightweight AWS Signature Version 4 (SigV4) request signing and secret scrubbing."""

from __future__ import annotations

import hashlib
import hmac
import re
import urllib.parse
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

_SIGV4_ALGORITHM = "AWS4-HMAC-SHA256"
_WHITESPACE_RE = re.compile(r"[ \t]+")
_CREDENTIAL_RE = re.compile(r"(Credential=)[^,\s]+")
_SIGNATURE_RE = re.compile(r"(Signature=)[0-9a-fA-F]{64}")
_SESSION_TOKEN_RE = re.compile(r"(?i)(x-amz-security-token\s*[:=]\s*)[^\s,;]+")


@dataclass(frozen=True)
class SigV4Credentials:
    """AWS SigV4 credentials with redacted ``repr`` to prevent secret leaks."""

    access_key_id: str
    secret_access_key: str
    session_token: str | None = None

    def __post_init__(self) -> None:
        if not self.access_key_id.strip():
            raise ValueError("access_key_id must be non-empty")
        if not self.secret_access_key.strip():
            raise ValueError("secret_access_key must be non-empty")
        if self.session_token is not None and not self.session_token.strip():
            raise ValueError("session_token must be non-empty when provided")

    def __repr__(self) -> str:
        tok = "'<redacted>'" if self.session_token is not None else "None"
        return (
            "SigV4Credentials(access_key_id='<redacted>', "
            f"secret_access_key='<redacted>', session_token={tok})"
        )


@dataclass(frozen=True)
class SignedRequest:
    """Result of signing an HTTP request with AWS SigV4."""

    canonical_request: str
    string_to_sign: str
    credential_scope: str
    signed_headers: str
    signature: str
    headers: dict[str, str]


def scrub_secrets(text: str, secrets: Iterable[str | None] = ()) -> str:
    """Redact credential values, SigV4 signatures, and security tokens from log/error text."""
    out = text
    for secret in sorted({s for s in secrets if s}, key=len, reverse=True):
        out = out.replace(secret, "[REDACTED]")
    out = _CREDENTIAL_RE.sub(r"\1[REDACTED]", out)
    out = _SIGNATURE_RE.sub(r"\1[REDACTED]", out)
    out = _SESSION_TOKEN_RE.sub(r"\1[REDACTED]", out)
    return out


def uri_encode(value: str, *, encode_slash: bool = True) -> str:
    """RFC 3986 URI percent-encoding with uppercase hex."""
    safe = "-_.~" if encode_slash else "-_.~/"
    return urllib.parse.quote(value, safe=safe)


def canonical_query_string(params: Sequence[tuple[str, str]]) -> str:
    """Canonicalize query parameters by URI-encoded ``(name, value)`` sort order."""
    if not params:
        return ""
    encoded = sorted(
        (uri_encode(k, encode_slash=True), uri_encode(v, encode_slash=True)) for k, v in params
    )
    return "&".join(f"{k}={v}" for k, v in encoded)


def format_host_header(scheme: str, hostname: str, port: int | None) -> str:
    """Format the canonical HTTP ``host`` header value."""
    host = hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    default_port = 443 if scheme == "https" else 80 if scheme == "http" else None
    if port is None or port == default_port:
        return host
    return f"{host}:{port}"


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def derive_signing_key(
    secret_access_key: str,
    date_stamp: str,
    region: str,
    service: str,
) -> bytes:
    """Derive the 4-step AWS SigV4 signing key."""
    k_date = _hmac_sha256(("AWS4" + secret_access_key).encode("utf-8"), date_stamp)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    return _hmac_sha256(k_service, "aws4_request")


def sign_sigv4(
    *,
    method: str,
    canonical_uri: str,
    query_params: Sequence[tuple[str, str]],
    host: str,
    headers: Mapping[str, str],
    payload: bytes,
    credentials: SigV4Credentials,
    region: str,
    service: str = "s3",
    timestamp: datetime | None = None,
    include_content_sha256_header: bool = True,
) -> SignedRequest:
    """Sign an HTTP request using AWS SigV4 with an explicit SHA-256 payload digest."""
    if not canonical_uri.startswith("/"):
        raise ValueError("canonical_uri must start with '/'")
    if not region.strip():
        raise ValueError("region must be non-empty")

    now = datetime.now(UTC) if timestamp is None else timestamp
    if now.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    now_utc = now.astimezone(UTC)
    amz_date = now_utc.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now_utc.strftime("%Y%m%d")

    payload_hash = hashlib.sha256(payload).hexdigest()

    normalized: dict[str, str] = {}
    for raw_k, raw_v in headers.items():
        k = raw_k.strip().lower()
        if not k:
            raise ValueError("header name must be non-empty")
        if k in normalized:
            raise ValueError(f"duplicate header key after normalization: {k}")
        normalized[k] = _WHITESPACE_RE.sub(" ", raw_v.strip())

    normalized["host"] = host.strip()
    normalized["x-amz-date"] = amz_date
    if include_content_sha256_header:
        normalized["x-amz-content-sha256"] = payload_hash
    if credentials.session_token is not None:
        normalized["x-amz-security-token"] = credentials.session_token.strip()

    sorted_keys = sorted(normalized)
    canonical_headers = "".join(f"{k}:{normalized[k]}\n" for k in sorted_keys)
    signed_headers = ";".join(sorted_keys)
    canonical_qs = canonical_query_string(query_params)

    canonical_request = "\n".join(
        (
            method.upper(),
            canonical_uri,
            canonical_qs,
            canonical_headers,
            signed_headers,
            payload_hash,
        )
    )
    credential_scope = f"{date_stamp}/{region}/{service}/aws4_request"
    canonical_request_hash = hashlib.sha256(canonical_request.encode("utf-8")).hexdigest()
    string_to_sign = "\n".join(
        (
            _SIGV4_ALGORITHM,
            amz_date,
            credential_scope,
            canonical_request_hash,
        )
    )
    signing_key = derive_signing_key(
        credentials.secret_access_key,
        date_stamp,
        region,
        service,
    )
    signature = hmac.new(signing_key, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    out_headers = dict(normalized)
    out_headers["authorization"] = (
        f"{_SIGV4_ALGORITHM} "
        f"Credential={credentials.access_key_id}/{credential_scope},"
        f"SignedHeaders={signed_headers},"
        f"Signature={signature}"
    )

    return SignedRequest(
        canonical_request=canonical_request,
        string_to_sign=string_to_sign,
        credential_scope=credential_scope,
        signed_headers=signed_headers,
        signature=signature,
        headers=out_headers,
    )
