"""``traceq run``: analyse a released corpus into a run folder.

Usage::

    traceq run CORPUS_DIR [--equipment TAG] [--out runs] [--recordings recordings]
        [--model M] [--llm cloud|pabrik|no-llm] [--live] [--max-usd 1]
        [--max-live-calls N] [--deadline-minutes M] [--min-interval-s S] [--no-vendor-reuse]
        [--base-url URL] [--structured-output json_schema|tool]
        [--thinking-param both|enable_thinking|thinking_mode|none]
        [--review-package PACKAGE_DIR --package-recordings DIR [--draft-rev N]]
    traceq serve [--runs runs] [--corpus CORPUS_DIR] [--host 127.0.0.1] [--port 8000]
        [--issuer URL --database URL [--audience traceq] [--role-claim roles]]
        [--uploads DIR --upload-equipment TAG --recordings DIR --package-recordings DIR
            [--model M] [--upload-budget-usd 0]]
    traceq uploads cancel ID --by NAME [--database URL]   # else $TRACEQ_DATABASE_URL
    traceq audit export-head (--checkpoint-dir DIR | --s3-bucket BUCKET --s3-endpoint URL)
        [--instance-label LABEL] [--force] [--json]
    traceq audit verify [--checkpoint-dir DIR | --s3-bucket BUCKET --s3-endpoint URL] [--json]
    traceq demo-issuer [--port 9000] [--audience traceq] [--role-claim roles]

Without ``--live`` every LLM call is replayed from ``--recordings`` and nothing is sent.
With ``--live``, calls not yet recorded go to Mode Cloud through the Batch API and are
recorded; the run refuses before sending when their estimated cost would pass
``--max-usd``. Exit code 0 on success, 2 when a recording is missing, the budget refuses,
a scan is neither cached nor readable (OCR model not installed) or the corpus is unusable.

``--review-package`` takes a released Review Package for the corpus and Equipment: the
Equipment calls replay from ``--recordings``, which is read and never written, and are never
sent, also with ``--live``; the package's calls and ingest are recorded in
``--package-recordings``. A package holds several revisions of its draft; ``--draft-rev`` picks
one (the latest by default) and exactly one document of that revision is read.

``--llm no-llm`` runs the No-LLM Baseline (#193) instead of the model: every prompt is
answered by rules over the request text, from the ingest cache in ``--recordings``, with no
LLM call and no recording. Its model is ``no-llm-v1``; it cannot be combined with ``--live``
or ``--review-package`` (exit code 2). The demo and ``traceq serve`` never use it.

``--llm pabrik`` runs Mode Pabrik (ADR 0004, spec #442): an OpenAI-compatible chat endpoint,
by default AI Singapore's hosted API (``--base-url https://api.sea-lion.ai/v1``) and the model
``aisingapore/Qwen-SEA-LION-v4.5-27B-IT``. ``--model`` defaults per ``--llm``
(``claude-haiku-5-5`` for Mode Cloud), so a replay finds the recordings of its mode. Without
``--live`` it replays like Mode Cloud; with ``--live`` it needs ``--equipment`` and the
endpoint's key in the environment variable ``TRACEQ_PABRIK_API_KEY`` (never logged, recorded
or printed), and sends calls one at a time, each recorded as soon as it is answered.
``--structured-output`` picks how the schema is asked for (the endpoint's JSON-schema response
format with ``strict: true``, or as the fallback a forced function call); ``--thinking-param``
picks which chat-template parameter asks thinking off (``both`` by default, ``none`` for an
endpoint that refuses them; the run metadata records what was sent). A live run that fails, or
stops at a brake, resumes when the same command is run again: recorded calls replay and only
the rest is sent. ``traceq serve`` and uploads stay Mode Cloud only.

``--max-live-calls N`` refuses the live call that would pass N; ``--deadline-minutes M`` stops
live sending once M minutes have passed since the first live call; ``--min-interval-s S`` sets
the least seconds between starts of two live requests (default 6.5; set 0 for self-hosted vLLM).
All three brake Mode Pabrik, whose model is priced at 0, beside ``--max-usd``, and need
``--llm pabrik --live``. The
deadline is checked before every HTTP request and every back-off, so a run overruns it by at
most one HTTP request in flight (its timeout is 300 s per phase: connect, write, read). A
failed LLM call (an answer still unusable after it was asked again, an HTTP error with the
endpoint's text, a brake) exits with code 2 and its message.

``--no-vendor-reuse`` drafts a Test Step for every requirement, also those the vendor
covered, for the "could be saved by reuse" framing. Eval runs keep the default
(``vendor_reuse`` true), which scorer criterion 1 assumes.

``traceq serve`` starts the API over the run folders in ``--runs``; ``--corpus`` is the
released corpus they read, so a citation opens its page. Without ``--issuer`` and
``--database`` it is read-only and every database route answers 401; with both, a token of
that issuer opens the database routes (``--database``: a SQLAlchemy URL connecting as the
application role). It refuses to start with only one of the two.

``--uploads DIR`` (with ``--corpus``, ``--upload-equipment``, ``--recordings`` and
``--package-recordings``) turns on the browser upload of a Protocol Draft for that Equipment
and runs the one upload worker inside the server. Uploaded files and packages are kept in DIR.
``--upload-budget-usd`` is the ceiling of live spend over all uploads: with 0 (the default)
nothing is ever sent, and an upload is accepted only when every page of its draft already has a
recording as the revision it would become (the prompt names the revision). Above 0 the Mode
Cloud adapter reads a revision with no recording, within the ceiling.

``traceq uploads cancel ID`` is the owner's way to stop an upload that no worker will finish
(the server restarted without ``--uploads``, or died while the job ran): the ``queued`` or
``running`` job ``ID`` fails as cancelled, its reservation is released (a running one is charged
its whole reservation, as its live cost is not known) and the Audit Trail names ``--by`` as who
cancelled it. ``--by`` is a label the operator types, not a verified identity: the entry also
records the database role (``current_user``) and the operating-system user that ran it, and any
database credential able to ``UPDATE`` ``upload_jobs`` and ``upload_budget`` can run the command.
The database is a SQLAlchemy URL connecting as the owner role, read from the environment
variable ``TRACEQ_DATABASE_URL`` (``--database`` also works, but a command line is visible to
every user of the machine in its process list, password included). Exit code 0 on success, 2
when the job does not exist or is already over. A server started without ``--uploads`` fails,
by itself, the ``queued`` uploads that have waited over ten minutes.

``traceq demo-issuer`` starts the demo OIDC issuer on ``http://127.0.0.1:PORT`` (never
another interface): demo identities without a password, for the demo only.
"""

from __future__ import annotations

import argparse
import math
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy import URL

    from traceq.audit.sinks import ChainHeadSink, S3ObjectLockSink

from traceq.ai import LLM, BudgetExceeded, LLMError, MissingRecording
from traceq.ai.pabrik_settings import API_KEY_ENV as PABRIK_KEY_ENV
from traceq.ai.pabrik_settings import (
    MAX_TOKENS_PARAMS,
    PABRIK_BASE_URL,
    PABRIK_MIN_INTERVAL_S,
    PABRIK_MODEL,
    REASONING_EFFORTS,
    STRUCTURED_OUTPUTS,
    THINKING_PARAMS,
)
from traceq.documents import OcrUnavailable
from traceq.uploads.os_limits import (
    DEFAULT_WORKER_MAX_ADDRESS_SPACE_MB,
    DEFAULT_WORKER_MAX_CPU_SECONDS,
    DEFAULT_WORKER_MAX_FILE_MB,
    DEFAULT_WORKER_MAX_MEMORY_MB,
    DEFAULT_WORKER_MAX_OPEN_FILES,
    DEFAULT_WORKER_MAX_PROCESSES,
    DEFAULT_WORKER_THREADS,
    MAX_WORKER_MAX_ADDRESS_SPACE_MB,
    MAX_WORKER_MAX_CPU_SECONDS,
    MAX_WORKER_MAX_FILE_MB,
    MAX_WORKER_MAX_MEMORY_MB,
    MAX_WORKER_MAX_OPEN_FILES,
    MAX_WORKER_MAX_PROCESSES,
    MAX_WORKER_THREADS,
    WorkerResourceLimits,
)
from traceq.uploads.runner import (
    DEFAULT_BATCH_DEADLINE_SECONDS,
    DEFAULT_UPLOAD_MAX_MB,
    DEFAULT_UPLOAD_MAX_PAGES,
    DEFAULT_VAULT_MAX_PDF_MB,
    DEFAULT_VAULT_MAX_RUN_PAGES,
    DEFAULT_VAULT_MAX_SCAN_PAGES,
    DEFAULT_VAULT_MAX_TEXT_PAGES,
    DEFAULT_VAULT_MAX_XLSX_MB,
    MAX_UPLOAD_MAX_MB,
    MAX_UPLOAD_MAX_PAGES,
    MAX_VAULT_MAX_PDF_MB,
    MAX_VAULT_MAX_RUN_PAGES,
    MAX_VAULT_MAX_SCAN_PAGES,
    MAX_VAULT_MAX_TEXT_PAGES,
    MAX_VAULT_MAX_XLSX_MB,
)

DEFAULT_MODEL = "claude-haiku-5-5"

UPLOAD_BATCH_DEADLINE_SECONDS = DEFAULT_BATCH_DEADLINE_SECONDS
"""How long a live batch of an upload may run before it is cancelled and the job fails."""


DATABASE_ENV = "TRACEQ_DATABASE_URL"
AUDIT_DATABASE_ENV = "TRACEQ_AUDIT_DATABASE_URL"
WORKER_DATABASE_ENV = "TRACEQ_WORKER_DATABASE_URL"
S3_ACCESS_KEY_ENV = "TRACEQ_S3_ACCESS_KEY_ID"
S3_SECRET_KEY_ENV = "TRACEQ_S3_SECRET_ACCESS_KEY"
S3_SESSION_TOKEN_ENV = "TRACEQ_S3_SESSION_TOKEN"
"""The environment variable ``traceq uploads cancel`` reads the database URL from."""


def _s3_env_secrets() -> tuple[str | None, ...]:
    return (
        os.environ.get(S3_ACCESS_KEY_ENV),
        os.environ.get(S3_SECRET_KEY_ENV),
        os.environ.get(S3_SESSION_TOKEN_ENV),
    )


def _audit_db_url() -> str:
    return (
        os.environ.get(AUDIT_DATABASE_ENV, "").strip() or os.environ.get(DATABASE_ENV, "").strip()
    )


def _add_s3_sink_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--s3-endpoint", help="S3-compatible endpoint URL (https:// required)")
    parser.add_argument("--s3-region", default="us-east-1", help="S3 signing region")
    parser.add_argument("--s3-prefix", default="", help="optional object key prefix")
    parser.add_argument(
        "--s3-lock-mode",
        choices=("COMPLIANCE", "GOVERNANCE"),
        default="COMPLIANCE",
        help="S3 Object Lock retention mode (default: COMPLIANCE)",
    )
    parser.add_argument(
        "--s3-retention-days",
        type=int,
        default=365,
        help="S3 Object Lock retention duration in days (default: 365)",
    )
    parser.add_argument(
        "--s3-virtual-hosted",
        action="store_true",
        help="use virtual-hosted-style S3 URLs instead of path-style",
    )
    parser.add_argument(
        "--s3-allow-insecure-loopback",
        action="store_true",
        help="allow http:// only for 127.0.0.1/localhost during local testing",
    )


def _build_audit_sink(
    args: argparse.Namespace,
) -> tuple[ChainHeadSink | None, S3ObjectLockSink | None]:
    """Return ``(sink, closable_s3_sink)`` from parsed CLI options and env vars."""
    from traceq.audit.sinks import LocalCheckpointSink, S3ObjectLockSink, SigV4Credentials

    if args.checkpoint_dir is not None:
        return LocalCheckpointSink(args.checkpoint_dir), None

    if args.s3_bucket is not None:
        access_key = os.environ.get(S3_ACCESS_KEY_ENV, "").strip()
        secret_key = os.environ.get(S3_SECRET_KEY_ENV, "").strip()
        session_token = os.environ.get(S3_SESSION_TOKEN_ENV, "").strip() or None
        if not access_key or not secret_key:
            raise ValueError(
                f"S3 sink requires {S3_ACCESS_KEY_ENV} and {S3_SECRET_KEY_ENV} in environment"
            )
        if not args.s3_endpoint:
            raise ValueError("--s3-bucket requires --s3-endpoint")
        creds = SigV4Credentials(
            access_key_id=access_key,
            secret_access_key=secret_key,
            session_token=session_token,
        )
        s3_sink = S3ObjectLockSink(
            endpoint_url=args.s3_endpoint,
            bucket=args.s3_bucket,
            region=args.s3_region,
            credentials=creds,
            prefix=args.s3_prefix,
            object_lock_mode=args.s3_lock_mode,
            retention_days=args.s3_retention_days,
            path_style=not args.s3_virtual_hosted,
            allow_insecure_loopback=args.s3_allow_insecure_loopback,
        )
        return s3_sink, s3_sink

    if args.s3_endpoint and args.s3_bucket is None:
        raise ValueError("--s3-endpoint requires --s3-bucket")

    return None, None


def _parse_audit_db_url(raw_url: str) -> URL:
    """Parse DB URL safely without leaking credentials in SQLAlchemy ArgumentError messages."""
    from sqlalchemy import make_url
    from sqlalchemy.exc import ArgumentError

    try:
        return make_url(raw_url)
    except (ArgumentError, ValueError) as exc:
        raise ValueError("invalid database URL; check credentials and URL encoding") from exc


def _audit_export_head(args: argparse.Namespace) -> int:
    import json

    from sqlalchemy import create_engine
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session

    from traceq.audit.chain import format_utc_timestamp
    from traceq.audit.sigv4 import scrub_secrets
    from traceq.audit.sinks import CheckpointError, export_chain_head

    url = _audit_db_url()
    if not url:
        print(
            f"traceq audit export-head: set {AUDIT_DATABASE_ENV} or {DATABASE_ENV}",
            file=sys.stderr,
        )
        return 2

    secrets = _s3_env_secrets()
    try:
        parsed_url = _parse_audit_db_url(url)
    except ValueError as exc:
        print(f"traceq audit export-head: {exc}", file=sys.stderr)
        return 2
    if parsed_url.password and len(parsed_url.password) >= 4:
        secrets = (*secrets, parsed_url.password)

    s3_to_close: S3ObjectLockSink | None = None
    db_engine = None
    try:
        sink, s3_to_close = _build_audit_sink(args)
        if sink is None:
            raise ValueError("either --checkpoint-dir or --s3-bucket is required")
    except (CheckpointError, ValueError) as exc:
        print(
            f"traceq audit export-head: {scrub_secrets(str(exc), secrets)}",
            file=sys.stderr,
        )
        return 2

    try:
        db_engine = create_engine(parsed_url)
        with Session(db_engine) as session, session.begin():
            res = export_chain_head(
                session,
                sink,
                instance_label=args.instance_label,
                force=args.force,
                statement_timeout_ms=args.statement_timeout_ms,
            )
    except (CheckpointError, ValueError, SQLAlchemyError) as exc:
        print(
            f"traceq audit export-head: {scrub_secrets(str(exc), secrets)}",
            file=sys.stderr,
        )
        return 2
    finally:
        if s3_to_close is not None:
            s3_to_close.close()
        if db_engine is not None:
            db_engine.dispose()

    if args.json:
        payload: dict[str, object] = {
            "exported": res.exported,
            "skipped_reason": res.skipped_reason,
            "location": res.location,
            "checkpoint": None if res.checkpoint is None else res.checkpoint.to_dict(),
        }
        print(json.dumps(payload, sort_keys=True))
    elif res.exported and res.checkpoint is not None:
        cp = res.checkpoint
        print(
            f"exported checkpoint {cp.checkpoint_seq} (chain_seq={cp.chain_seq}, "
            f"exported_at={format_utc_timestamp(cp.exported_at)}, location={res.location})"
        )
    else:
        print(f"skipped: {res.skipped_reason}")
    return 0


def _audit_verify(args: argparse.Namespace) -> int:
    import json

    from sqlalchemy import create_engine
    from sqlalchemy.exc import SQLAlchemyError
    from sqlalchemy.orm import Session

    from traceq.audit.sigv4 import scrub_secrets
    from traceq.audit.sinks import CheckpointError, verify_chain_with_checkpoints

    url = _audit_db_url()
    if not url:
        print(
            f"traceq audit verify: set {AUDIT_DATABASE_ENV} or {DATABASE_ENV}",
            file=sys.stderr,
        )
        return 2

    secrets = _s3_env_secrets()
    try:
        parsed_url = _parse_audit_db_url(url)
    except ValueError as exc:
        print(f"traceq audit verify: {exc}", file=sys.stderr)
        return 2
    if parsed_url.password and len(parsed_url.password) >= 4:
        secrets = (*secrets, parsed_url.password)

    s3_to_close: S3ObjectLockSink | None = None
    db_engine = None
    try:
        sink, s3_to_close = _build_audit_sink(args)
    except (CheckpointError, ValueError) as exc:
        print(
            f"traceq audit verify: {scrub_secrets(str(exc), secrets)}",
            file=sys.stderr,
        )
        return 2

    try:
        db_engine = create_engine(parsed_url)
        with Session(db_engine) as session, session.begin():
            res = verify_chain_with_checkpoints(
                session,
                sink,
                batch_size=args.batch_size,
                statement_timeout_ms=args.statement_timeout_ms,
            )
    except (CheckpointError, ValueError, SQLAlchemyError) as exc:
        print(
            f"traceq audit verify: {scrub_secrets(str(exc), secrets)}",
            file=sys.stderr,
        )
        return 2
    finally:
        if s3_to_close is not None:
            s3_to_close.close()
        if db_engine is not None:
            db_engine.dispose()

    safe_failure_reason = (
        None if res.failure_reason is None else scrub_secrets(res.failure_reason, secrets)
    )
    if args.json:
        payload: dict[str, object] = {
            "valid": res.valid,
            "checked_rows": res.db_result.checked_rows,
            "head_chain_seq": res.db_result.head_chain_seq,
            "head_entry_hash": res.db_result.head_entry_hash,
            "first_broken_seq": res.db_result.first_broken_seq,
            "off_db_checked": res.off_db_checked,
            "checkpoints_checked": res.checkpoints_checked,
            "max_checkpoint_seq": res.max_checkpoint_seq,
            "max_checkpoint_chain_seq": res.max_checkpoint_chain_seq,
            "failure_reason": safe_failure_reason,
        }
        print(json.dumps(payload, sort_keys=True))
    elif res.valid:
        suffix = (
            f"; off-DB checkpoints verified={res.checkpoints_checked}" if res.off_db_checked else ""
        )
        print(
            f"verified {res.db_result.checked_rows} audit_trail entries "
            f"(head_chain_seq={res.db_result.head_chain_seq}{suffix})"
        )
    else:
        print(f"traceq audit verify failed: {safe_failure_reason}", file=sys.stderr)

    return 0 if res.valid else 2


def _os_user() -> str:
    import getpass

    try:
        return getpass.getuser()
    except Exception:  # no user name in the environment (some containers)
        return "unknown"


def _cancel_upload(job_id: int, database: str | None, by: str) -> int:
    """``traceq uploads cancel``: the exit code, with the outcome on stdout or stderr."""
    import os

    from sqlalchemy import make_url, text

    from traceq.audit import Actor
    from traceq.db import engine, transaction
    from traceq.uploads import store

    name = by.strip()
    if not name:
        print("traceq uploads cancel: --by must name who cancels the upload", file=sys.stderr)
        return 2
    url = database or os.environ.get(DATABASE_ENV, "")
    if not url:
        print(
            f"traceq uploads cancel: set the environment variable {DATABASE_ENV} (or pass"
            " --database)",
            file=sys.stderr,
        )
        return 2
    actor = Actor(subject=f"cli:{name}", issuer="traceq-cli", name=name)
    try:
        with transaction(engine(make_url(url))) as session:
            role = str(session.execute(text("SELECT current_user")).scalar_one())
            job = store.cancel(
                session, job_id, actor, operator={"db_user": role, "os_user": _os_user()}
            )
    except (store.UnknownJob, store.NotCancellable) as e:
        print(f"traceq uploads cancel: {e}", file=sys.stderr)
        return 2
    print(
        f"upload {job.id} ({job.equipment} revision {job.rev}) cancelled; charged"
        f" USD {job.cost_usd}, reservation of USD {job.reserved_usd} released"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="traceq")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("run", help="analyse a released corpus into a run folder")
    p.add_argument("corpus", type=Path, help="corpus directory holding manifest.json")
    p.add_argument("--equipment")
    p.add_argument("--out", type=Path, default=Path("runs"))
    p.add_argument("--recordings", type=Path, default=Path("recordings"))
    p.add_argument(
        "--model",
        help=f"default per --llm: {DEFAULT_MODEL} (cloud), {PABRIK_MODEL} (pabrik)",
    )
    p.add_argument(
        "--llm",
        choices=("cloud", "pabrik", "no-llm"),
        default="cloud",
        help="cloud: Mode Cloud, replayed or live; pabrik: Mode Pabrik, an OpenAI-compatible"
        f" endpoint, replayed or live (key in {PABRIK_KEY_ENV}); no-llm: the No-LLM Baseline,"
        " rules only",
    )
    p.add_argument("--live", action="store_true", help="send unrecorded calls to the API")
    p.add_argument("--max-usd", type=float, default=1.0)
    p.add_argument(
        "--max-live-calls",
        type=int,
        help="Mode Pabrik: refuse the live call that would pass this many (needs --live)",
    )
    p.add_argument(
        "--deadline-minutes",
        type=float,
        help="Mode Pabrik: stop live sending this many minutes after the first live call"
        " (needs --live); checked before every HTTP request and back-off, so a run overruns it"
        " by at most one HTTP request in flight (timeout 300 s per phase)",
    )
    p.add_argument(
        "--base-url",
        help=f"Mode Pabrik: the OpenAI-compatible endpoint (default {PABRIK_BASE_URL})",
    )
    p.add_argument(
        "--structured-output",
        choices=STRUCTURED_OUTPUTS,
        help="Mode Pabrik: ask for the schema as a JSON-schema response format, strict"
        " (default), or as the fallback a forced function call",
    )
    p.add_argument(
        "--thinking-param",
        choices=tuple(THINKING_PARAMS),
        help="Mode Pabrik: the chat-template parameter that asks thinking off (default both;"
        " none for an endpoint that refuses them)",
    )
    p.add_argument(
        "--max-tokens-param",
        choices=MAX_TOKENS_PARAMS,
        help="Mode Pabrik: request token limit field name (default max_tokens;"
        " max_completion_tokens for OpenAI reasoning-capable models)",
    )
    p.add_argument(
        "--reasoning-effort",
        choices=REASONING_EFFORTS,
        help="Mode Pabrik: optional reasoning_effort parameter sent to OpenAI-compatible endpoints",
    )
    p.add_argument(
        "--min-interval-s",
        type=float,
        default=None,
        help=(
            "Mode Pabrik: least seconds between starts of two live requests"
            f" (default {PABRIK_MIN_INTERVAL_S:g}; 0 for self-hosted vLLM; needs --live)"
        ),
    )
    p.add_argument(
        "--review-package",
        type=Path,
        help="released Review Package directory; the Equipment calls then only replay",
    )
    p.add_argument(
        "--package-recordings",
        type=Path,
        help="where a Review Package run records (--recordings is then only read)",
    )
    p.add_argument(
        "--draft-rev",
        type=int,
        help="the revision of the Review Package's draft to read (default: the latest)",
    )
    p.add_argument(
        "--no-vendor-reuse",
        dest="vendor_reuse",
        action="store_false",
        help="draft a Test Step for every requirement, also those the vendor covered",
    )
    s = commands.add_parser("serve", help="serve run folders read-only")
    s.add_argument("--runs", type=Path, default=Path("runs"))
    s.add_argument("--corpus", type=Path, help="released corpus directory holding manifest.json")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--issuer", help="trusted OIDC issuer URL, as its tokens name it")
    s.add_argument("--audience", default="traceq", help="what a token must be issued for")
    s.add_argument("--role-claim", default="roles", help="the claim holding the roles")
    s.add_argument("--database", help="database URL, connecting as the application role")
    s.add_argument(
        "--worker-database",
        help=(
            f"database URL for the upload worker role (default: ${WORKER_DATABASE_ENV};"
            " prefer the environment variable so the password stays out of the process list)"
        ),
    )
    s.add_argument("--uploads", type=Path, help="directory for uploaded drafts; turns uploads on")
    s.add_argument("--upload-equipment", help="the one Equipment uploads are accepted for")
    s.add_argument("--recordings", type=Path, default=Path("recordings"))
    s.add_argument("--package-recordings", type=Path, help="recordings and ingest of drafts")
    s.add_argument("--model", default=DEFAULT_MODEL)
    s.add_argument("--upload-budget-usd", type=float, default=0.0)
    s.add_argument("--upload-max-open-jobs-per-user", type=int, default=2)
    s.add_argument("--upload-max-reserved-usd-per-user", type=float, default=0.25)
    s.add_argument("--upload-rate-limit-requests", type=int, default=10)
    s.add_argument("--upload-rate-limit-window-seconds", type=float, default=60.0)
    s.add_argument(
        "--upload-max-mb",
        type=int,
        default=DEFAULT_UPLOAD_MAX_MB,
        help=f"maximum Protocol Draft PDF size in MiB (1-{MAX_UPLOAD_MAX_MB})",
    )
    s.add_argument(
        "--upload-max-pages",
        type=int,
        default=DEFAULT_UPLOAD_MAX_PAGES,
        help=f"maximum Protocol Draft PDF pages (1-{MAX_UPLOAD_MAX_PAGES})",
    )
    s.add_argument(
        "--upload-vault-max-pdf-mb",
        type=int,
        default=DEFAULT_VAULT_MAX_PDF_MB,
        help=f"maximum Vault PDF size in MiB (1-{MAX_VAULT_MAX_PDF_MB})",
    )
    s.add_argument(
        "--upload-vault-max-xlsx-mb",
        type=int,
        default=DEFAULT_VAULT_MAX_XLSX_MB,
        help=f"maximum Vault XLSX size in MiB (1-{MAX_VAULT_MAX_XLSX_MB})",
    )
    s.add_argument(
        "--upload-vault-max-text-pages",
        type=int,
        default=DEFAULT_VAULT_MAX_TEXT_PAGES,
        help=f"maximum Vault born-digital PDF pages (1-{MAX_VAULT_MAX_TEXT_PAGES})",
    )
    s.add_argument(
        "--upload-vault-max-scan-pages",
        type=int,
        default=DEFAULT_VAULT_MAX_SCAN_PAGES,
        help=f"maximum Vault scanned PDF pages (1-{MAX_VAULT_MAX_SCAN_PAGES})",
    )
    s.add_argument(
        "--upload-vault-max-run-pages",
        type=int,
        default=DEFAULT_VAULT_MAX_RUN_PAGES,
        help=f"maximum combined active pages per Vault analysis run (1-{MAX_VAULT_MAX_RUN_PAGES})",
    )
    s.add_argument(
        "--upload-worker-max-memory-mb",
        type=int,
        default=DEFAULT_WORKER_MAX_MEMORY_MB,
        help=(
            "worker Job Object memory cap in MiB on Windows; 0 disables"
            f" (0-{MAX_WORKER_MAX_MEMORY_MB})"
        ),
    )
    s.add_argument(
        "--upload-worker-max-processes",
        type=int,
        default=DEFAULT_WORKER_MAX_PROCESSES,
        help=(
            "worker Job Object active-process cap on Windows; 0 disables"
            f" (0-{MAX_WORKER_MAX_PROCESSES})"
        ),
    )
    s.add_argument(
        "--upload-worker-max-cpu-seconds",
        type=int,
        default=DEFAULT_WORKER_MAX_CPU_SECONDS,
        help=f"worker CPU/job time cap in seconds; 0 disables (0-{MAX_WORKER_MAX_CPU_SECONDS})",
    )
    s.add_argument(
        "--upload-worker-max-file-mb",
        type=int,
        default=DEFAULT_WORKER_MAX_FILE_MB,
        help=f"worker POSIX RLIMIT_FSIZE cap in MiB; 0 disables (0-{MAX_WORKER_MAX_FILE_MB})",
    )
    s.add_argument(
        "--upload-worker-max-open-files",
        type=int,
        default=DEFAULT_WORKER_MAX_OPEN_FILES,
        help=f"worker POSIX RLIMIT_NOFILE cap; 0 disables (0-{MAX_WORKER_MAX_OPEN_FILES})",
    )
    s.add_argument(
        "--upload-worker-max-address-space-mb",
        type=int,
        default=DEFAULT_WORKER_MAX_ADDRESS_SPACE_MB,
        help=(
            "worker POSIX RLIMIT_AS cap in MiB (opt-in; 0 disables,"
            f" 0-{MAX_WORKER_MAX_ADDRESS_SPACE_MB})"
        ),
    )
    s.add_argument(
        "--upload-worker-threads",
        type=int,
        default=DEFAULT_WORKER_THREADS,
        help=f"worker BLAS/OpenMP/Torch thread cap; 0 inherits (0-{MAX_WORKER_THREADS})",
    )
    s.add_argument(
        "--review-package",
        type=Path,
        help="released Review Package directory for opening its Protocol Draft PDF",
    )
    s.add_argument(
        "--demo-preset-equipment",
        help="enable transparent demo sample preset routes for this Equipment",
    )
    u = commands.add_parser("uploads", help="operate on browser uploads")
    uploads_commands = u.add_subparsers(dest="uploads_command", required=True)
    c = uploads_commands.add_parser(
        "cancel",
        help="fail a queued or running upload and release its reservation",
        epilog=(
            "--by is a label you type, not a verified identity: the Audit Trail entry also"
            " records the database role (current_user) and the operating-system user. Any"
            " database credential able to UPDATE upload_jobs and upload_budget can run this"
            f" command. The database URL is read from ${DATABASE_ENV}; --database works too but"
            " leaks the URL, password included, through the process list."
        ),
    )
    c.add_argument("job", type=int, help="the upload's id")
    c.add_argument(
        "--database",
        help=(
            f"database URL, connecting as the owner role (default: ${DATABASE_ENV}; passed here"
            " it is visible in the process list)"
        ),
    )
    c.add_argument(
        "--by",
        required=True,
        help="a label for who cancels it, written to the Audit Trail; not a verified identity",
    )
    i = commands.add_parser(
        "demo-issuer", help="start the demo OIDC issuer (demo identities, local machine only)"
    )
    i.add_argument("--port", type=int, default=9000)
    i.add_argument("--audience", default="traceq")
    i.add_argument("--role-claim", default="roles")

    audit_parser = commands.add_parser(
        "audit", help="export and independently verify audit_trail hash-chain checkpoints"
    )
    audit_commands = audit_parser.add_subparsers(dest="audit_command", required=True)

    exp = audit_commands.add_parser(
        "export-head",
        help="export the current audit_trail chain head to an off-DB checkpoint sink",
    )
    exp_sink = exp.add_mutually_exclusive_group(required=True)
    exp_sink.add_argument("--checkpoint-dir", type=Path, help="local/dev checkpoint directory")
    exp_sink.add_argument("--s3-bucket", help="S3 Object Lock bucket name")
    _add_s3_sink_args(exp)
    exp.add_argument("--instance-label", default="default", help="instance label in checkpoints")
    exp.add_argument("--force", action="store_true", help="export even if chain_seq is unchanged")
    exp.add_argument("--statement-timeout-ms", type=int, help="Postgres statement timeout in ms")
    exp.add_argument("--json", action="store_true", help="emit machine-readable JSON output")

    ver = audit_commands.add_parser(
        "verify",
        help="verify the in-DB audit_trail hash chain and optional off-DB checkpoints",
    )
    ver_sink = ver.add_mutually_exclusive_group(required=False)
    ver_sink.add_argument("--checkpoint-dir", type=Path, help="local/dev checkpoint directory")
    ver_sink.add_argument("--s3-bucket", help="S3 Object Lock bucket name")
    _add_s3_sink_args(ver)
    ver.add_argument("--batch-size", type=int, default=1000, help="DB verification batch size")
    ver.add_argument("--statement-timeout-ms", type=int, help="Postgres statement timeout in ms")
    ver.add_argument("--json", action="store_true", help="emit machine-readable JSON output")

    args = parser.parse_args(sys.argv[1:] if argv is None else argv)

    if args.command == "audit":
        if args.audit_command == "export-head":
            return _audit_export_head(args)
        return _audit_verify(args)

    if args.command == "demo-issuer":
        import uvicorn

        from traceq.identity.issuer import create_issuer

        url = f"http://127.0.0.1:{args.port}"
        app = create_issuer(url, audience=args.audience, role_claim=args.role_claim)
        uvicorn.run(app, host="127.0.0.1", port=args.port)
        return 0

    if args.command == "uploads":
        return _cancel_upload(args.job, args.database, args.by)

    if args.command == "serve":
        from traceq.uploads.runner import MAX_BUDGET_USD

        if not math.isfinite(args.upload_budget_usd) or not (
            0 <= args.upload_budget_usd <= MAX_BUDGET_USD
        ):
            print(
                f"traceq serve: --upload-budget-usd must be a finite number from 0 to"
                f" {MAX_BUDGET_USD:g}",
                file=sys.stderr,
            )
            return 2
        for flag, val, lo, hi in (
            ("--upload-max-mb", args.upload_max_mb, 1, MAX_UPLOAD_MAX_MB),
            ("--upload-max-pages", args.upload_max_pages, 1, MAX_UPLOAD_MAX_PAGES),
            ("--upload-vault-max-pdf-mb", args.upload_vault_max_pdf_mb, 1, MAX_VAULT_MAX_PDF_MB),
            ("--upload-vault-max-xlsx-mb", args.upload_vault_max_xlsx_mb, 1, MAX_VAULT_MAX_XLSX_MB),
            (
                "--upload-vault-max-text-pages",
                args.upload_vault_max_text_pages,
                1,
                MAX_VAULT_MAX_TEXT_PAGES,
            ),
            (
                "--upload-vault-max-scan-pages",
                args.upload_vault_max_scan_pages,
                1,
                MAX_VAULT_MAX_SCAN_PAGES,
            ),
            (
                "--upload-vault-max-run-pages",
                args.upload_vault_max_run_pages,
                1,
                MAX_VAULT_MAX_RUN_PAGES,
            ),
        ):
            if not (lo <= val <= hi):
                print(
                    f"traceq serve: {flag} must be a whole number from {lo} to {hi}",
                    file=sys.stderr,
                )
                return 2
        try:
            worker_limits = WorkerResourceLimits(
                max_memory_mb=args.upload_worker_max_memory_mb,
                max_processes=args.upload_worker_max_processes,
                max_cpu_seconds=args.upload_worker_max_cpu_seconds,
                max_file_mb=args.upload_worker_max_file_mb,
                max_open_files=args.upload_worker_max_open_files,
                max_address_space_mb=args.upload_worker_max_address_space_mb,
                threads=args.upload_worker_threads,
            )
        except ValueError as e:
            print(f"traceq serve: {e}", file=sys.stderr)
            return 2
        import uvicorn

        from traceq.app.api import create_app
        from traceq.identity import IdentitySettings

        identity = (
            None
            if args.issuer is None
            else IdentitySettings(
                issuer=args.issuer, audience=args.audience, role_claim=args.role_claim
            )
        )
        try:
            uploads = None
            if args.uploads is not None:
                if args.corpus is None or args.package_recordings is None:
                    print(
                        "traceq serve: --uploads needs --corpus and --package-recordings",
                        file=sys.stderr,
                    )
                    return 2
                from traceq.uploads import UploadSettings

                def _cloud() -> LLM:
                    from traceq.ai.cloud import CloudLLM

                    return CloudLLM(args.model, deadline_seconds=UPLOAD_BATCH_DEADLINE_SECONDS)

                uploads = UploadSettings(
                    equipment=args.upload_equipment,
                    store=args.uploads,
                    corpus=args.corpus,
                    recordings=args.recordings,
                    package_recordings=args.package_recordings,
                    model=args.model,
                    budget_usd=args.upload_budget_usd,
                    live=_cloud if args.upload_budget_usd > 0 else None,
                    max_bytes=args.upload_max_mb * 1024 * 1024,
                    max_pages=args.upload_max_pages,
                    max_pdf_bytes=args.upload_vault_max_pdf_mb * 1024 * 1024,
                    max_xlsx_bytes=args.upload_vault_max_xlsx_mb * 1024 * 1024,
                    max_text_pages=args.upload_vault_max_text_pages,
                    max_scan_pages=args.upload_vault_max_scan_pages,
                    max_run_pages=args.upload_vault_max_run_pages,
                    max_open_jobs_per_user=args.upload_max_open_jobs_per_user,
                    max_reserved_usd_per_user=args.upload_max_reserved_usd_per_user,
                    rate_limit_requests=args.upload_rate_limit_requests,
                    rate_limit_window_seconds=args.upload_rate_limit_window_seconds,
                    worker_limits=worker_limits,
                )
            app = create_app(
                args.runs,
                args.corpus,
                identity=identity,
                database=args.database,
                worker_database=args.worker_database or os.environ.get(WORKER_DATABASE_ENV),
                uploads=uploads,
                run_worker=uploads is not None,
                review_package=args.review_package,
                demo_preset_equipment=args.demo_preset_equipment,
            )
        except ValueError as e:
            print(f"traceq serve: {e}", file=sys.stderr)
            return 2
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    from traceq.runs.run import run

    def refuse(message: str) -> int:
        print(f"traceq run: {message}", file=sys.stderr)
        return 2

    brakes = (
        args.max_live_calls is not None
        or args.deadline_minutes is not None
        or args.min_interval_s is not None
    )
    pabrik_only = brakes or any(
        v is not None
        for v in (
            args.base_url,
            args.structured_output,
            args.thinking_param,
            args.max_tokens_param,
            args.reasoning_effort,
        )
    )
    if pabrik_only and args.llm != "pabrik":
        return refuse(
            "--base-url, --structured-output, --thinking-param, --max-tokens-param,"
            " --reasoning-effort, --max-live-calls, --deadline-minutes and --min-interval-s"
            " need --llm pabrik"
        )
    if brakes and not args.live:
        return refuse(
            "--max-live-calls, --deadline-minutes and --min-interval-s brake a live run: add --live"
        )
    if args.max_live_calls is not None and args.max_live_calls < 1:
        return refuse("--max-live-calls must be at least 1")
    if args.deadline_minutes is not None and not (
        math.isfinite(args.deadline_minutes) and args.deadline_minutes > 0
    ):
        return refuse("--deadline-minutes must be a finite number above 0")
    if args.min_interval_s is not None and not (
        math.isfinite(args.min_interval_s) and args.min_interval_s >= 0
    ):
        return refuse("--min-interval-s must be a finite number >= 0")
    model = args.model or (PABRIK_MODEL if args.llm == "pabrik" else DEFAULT_MODEL)
    deadline_seconds = None if args.deadline_minutes is None else args.deadline_minutes * 60
    answers = None
    if args.llm == "no-llm":
        if args.live:
            print("traceq run: --llm no-llm makes no LLM calls; drop --live", file=sys.stderr)
            return 2
        from traceq.runs.no_llm import NoLLM

        answers = NoLLM()
        model = answers.model
    live: LLM | None = None
    if args.live and args.llm == "pabrik":
        if args.equipment is None:
            return refuse("--llm pabrik --live needs --equipment (one Equipment per live run)")
        key = os.environ.get(PABRIK_KEY_ENV, "")
        if not key:
            return refuse(f"--llm pabrik --live needs the endpoint's key in {PABRIK_KEY_ENV}")
        from traceq.ai.pabrik import PabrikLLM

        live = PabrikLLM(
            model,
            api_key=key,
            base_url=args.base_url or PABRIK_BASE_URL,
            structured_output=args.structured_output or "json_schema",
            thinking_param=args.thinking_param or "both",
            max_tokens_param=args.max_tokens_param or "max_tokens",
            reasoning_effort=args.reasoning_effort,
            deadline_seconds=deadline_seconds,
            min_interval_s=(
                PABRIK_MIN_INTERVAL_S if args.min_interval_s is None else args.min_interval_s
            ),
        )
    elif args.live:
        from traceq.ai.cloud import CloudLLM

        live = CloudLLM(model)
    try:
        out = run(
            args.corpus,
            args.out,
            args.recordings,
            model,
            equipment=args.equipment,
            live=live,
            max_usd=args.max_usd,
            vendor_reuse=args.vendor_reuse,
            review_package=args.review_package,
            draft_rev=args.draft_rev,
            package_recordings=args.package_recordings,
            answers=answers,
            max_live_calls=args.max_live_calls,
            deadline_seconds=deadline_seconds,
        )
    except (
        MissingRecording,
        BudgetExceeded,
        LLMError,
        OcrUnavailable,
        FileNotFoundError,
        ValueError,
    ) as e:
        print(f"traceq run: {e}", file=sys.stderr)
        return 2
    m = out.metadata
    print(
        f"{out.folder}: {len(out.submission.requirements)} requirements,"
        f" {m['calls']['total']} calls ({m['calls']['live']} live),"
        f" cost ${m['cost_usd']}, dropped {len(m['dropped'])} claims"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
