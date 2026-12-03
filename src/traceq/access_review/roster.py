"""Provider-agnostic IdP roster JSON schema and strict size/shape parser (#547)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    ValidationInfo,
    field_validator,
)

ROSTER_MAX_BYTES = 512 * 1024
ROSTER_MAX_USERS = 5_000
ROSTER_MAX_ROLES_PER_USER = 64
ROSTER_MAX_STRING_LENGTH = 200
ROSTER_STALE_HOURS = 24


class RosterTooLarge(ValueError):
    """Raised when an IdP roster payload exceeds the 512 KB byte cap."""


class RosterInvalid(ValueError):
    """Raised when an IdP roster payload fails strict schema or sanity checks."""


def _require_non_blank(value: str, field_name: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be blank")
    if len(value) > ROSTER_MAX_STRING_LENGTH:
        raise ValueError(f"{field_name} exceeds {ROSTER_MAX_STRING_LENGTH} characters")
    return value


class IdpRosterUser(BaseModel):
    """One user entry in an exported IdP roster JSON."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    subject: Annotated[str, Field(min_length=1, max_length=ROSTER_MAX_STRING_LENGTH)]
    display_name: Annotated[str, Field(min_length=1, max_length=ROSTER_MAX_STRING_LENGTH)]
    enabled: StrictBool
    roles: tuple[
        Annotated[str, Field(min_length=1, max_length=ROSTER_MAX_STRING_LENGTH)],
        ...,
    ] = Field(max_length=ROSTER_MAX_ROLES_PER_USER)

    @field_validator("subject", "display_name")
    @classmethod
    def _check_non_blank_str(cls, v: str, info: ValidationInfo) -> str:
        field_name = info.field_name or "value"
        return _require_non_blank(v, field_name)

    @field_validator("roles")
    @classmethod
    def _check_roles(cls, roles: tuple[str, ...]) -> tuple[str, ...]:
        if len(roles) > ROSTER_MAX_ROLES_PER_USER:
            raise ValueError(f"roles exceeds {ROSTER_MAX_ROLES_PER_USER} entries")
        return tuple(_require_non_blank(r, "role") for r in roles)


class IdpRoster(BaseModel):
    """Provider-agnostic IdP roster JSON (`schema_version = 1`)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    issuer: Annotated[str, Field(min_length=1, max_length=ROSTER_MAX_STRING_LENGTH)]
    exported_at: datetime
    users: tuple[IdpRosterUser, ...] = Field(max_length=ROSTER_MAX_USERS)

    @field_validator("issuer")
    @classmethod
    def _check_issuer(cls, v: str) -> str:
        return _require_non_blank(v, "issuer")

    @field_validator("exported_at")
    @classmethod
    def _check_exported_at(cls, v: datetime) -> datetime:
        if v.tzinfo is None:
            raise ValueError("exported_at must include a timezone offset")
        return v.astimezone(UTC)

    @field_validator("users")
    @classmethod
    def _check_unique_subjects(cls, users: tuple[IdpRosterUser, ...]) -> tuple[IdpRosterUser, ...]:
        if len(users) > ROSTER_MAX_USERS:
            raise ValueError(f"users exceeds {ROSTER_MAX_USERS} entries")
        seen: set[str] = set()
        for user in users:
            if user.subject in seen:
                raise ValueError(f"duplicate subject in IdP roster: {user.subject!r}")
            seen.add(user.subject)
        return users


@dataclass(frozen=True)
class ParsedRoster:
    roster: IdpRoster
    roster_sha256: str


def _canonical_roster_bytes(roster: IdpRoster) -> bytes:
    payload = roster.model_dump(mode="json")
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )


def prepare_idp_roster(roster: IdpRoster) -> ParsedRoster:
    """Validate serialized byte size of ``roster`` and compute canonical ``roster_sha256``."""
    canonical = _canonical_roster_bytes(roster)
    if len(canonical) > ROSTER_MAX_BYTES:
        raise RosterTooLarge(
            f"IdP roster exceeds {ROSTER_MAX_BYTES} bytes ({len(canonical)} bytes)"
        )
    return ParsedRoster(
        roster=roster,
        roster_sha256=hashlib.sha256(canonical).hexdigest(),
    )


def parse_idp_roster_json(raw: bytes | str) -> ParsedRoster:
    """Parse and validate raw UTF-8 JSON bytes/string for an IdP roster (`<= 512 KB`)."""
    raw_bytes = raw.encode("utf-8") if isinstance(raw, str) else raw
    if len(raw_bytes) > ROSTER_MAX_BYTES:
        raise RosterTooLarge(
            f"IdP roster exceeds {ROSTER_MAX_BYTES} bytes ({len(raw_bytes)} bytes)"
        )
    try:
        decoded = raw_bytes.decode("utf-8")
        obj: object = json.loads(decoded)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RosterInvalid(f"invalid IdP roster JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise RosterInvalid("IdP roster JSON must be an object")
    try:
        roster = IdpRoster.model_validate(obj)
    except ValidationError as exc:
        raise RosterInvalid(f"invalid IdP roster schema: {exc}") from exc
    return prepare_idp_roster(roster)
