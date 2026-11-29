"""Separate DB role for the upload worker and tie upload run_id to imported_runs (#480).

Audit M2 follow-up to #430 / migration 0026:

- ``traceq_app`` loses ``UPDATE`` on ``upload_jobs`` and ``spent_usd`` on ``upload_budget``
  (retaining ``UPDATE (reserved_usd)`` on ``upload_budget``, which migration 0026's deferred
  trigger pins to the sum of open jobs). A compromised app role can no longer walk a job
  ``queued -> running -> succeeded`` or raise ``spent_usd``.
- ``traceq_worker`` gets least-privilege access for ``Worker``: ``SELECT, UPDATE`` on
  ``upload_jobs``, ``SELECT, UPDATE (reserved_usd, spent_usd)`` on ``upload_budget``, and
  ``SELECT, INSERT`` on ``audit_trail`` and the import tables (``imported_runs``, ``proposals``,
  ``run_proposals``, ``document_versions``, ``review_rounds``, ``review_round_events``).
- Startup ``reap_queued`` runs through ``reap_stale_queued_uploads(interval)``, a hardened
  ``SECURITY DEFINER`` function owned by ``traceq_owner`` that enforces ``older_than >= 10
  minutes``, hardcodes ``UNSERVED_MESSAGE``, takes ``WORKER_LOCK``, and updates
  ``upload_jobs``, ``upload_budget``, and ``audit_trail`` atomically.
- Composite FK ``upload_jobs (run_id, equipment) -> imported_runs (run_id, equipment)``
  (default ``MATCH SIMPLE`` ignores ``run_id IS NULL``) ties every finished ``run_id`` to a
  real imported run of the same Equipment.
"""

from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

_UNSERVED_MESSAGE = (
    "uploads are not turned on on this server, so nothing would ever run this one; upload it"
    " again where uploads are on"
)
_WORKER_INSERT_TABLES = (
    "audit_trail",
    "imported_runs",
    "proposals",
    "run_proposals",
    "document_versions",
    "review_rounds",
    "review_round_events",
)


def upgrade() -> None:
    op.execute("""
        DO $pre$
        DECLARE
            bad_id bigint;
            bad_run text;
            bad_eq text;
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'traceq_worker') THEN
                RAISE EXCEPTION
                    'role traceq_worker does not exist: run roles.sql / ensure_roles() as admin'
                    ' before migration 0027';
            END IF;
            SELECT u.id, u.run_id, u.equipment INTO bad_id, bad_run, bad_eq
            FROM public.upload_jobs u
            WHERE u.run_id IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM public.imported_runs r
                  WHERE r.run_id = u.run_id AND r.equipment = u.equipment
              )
            LIMIT 1;
            IF FOUND THEN
                RAISE EXCEPTION
                    'upload_jobs row % references run_id % for equipment % which is missing'
                    ' from imported_runs: settle it before migration 0027',
                    bad_id, bad_run, bad_eq;
            END IF;
        END
        $pre$
    """)

    op.execute(
        "ALTER TABLE imported_runs ADD CONSTRAINT imported_runs_run_id_equipment_unique"
        " UNIQUE (run_id, equipment)"
    )
    op.execute(
        "ALTER TABLE upload_jobs ADD CONSTRAINT upload_jobs_run_id_equipment_fkey"
        " FOREIGN KEY (run_id, equipment) REFERENCES imported_runs (run_id, equipment)"
    )

    op.execute("REVOKE UPDATE ON upload_jobs FROM traceq_app")
    op.execute("REVOKE UPDATE ON upload_budget FROM traceq_app")
    op.execute("GRANT UPDATE (reserved_usd) ON upload_budget TO traceq_app")

    op.execute("GRANT USAGE ON SCHEMA public TO traceq_worker")
    op.execute("GRANT SELECT, UPDATE ON upload_jobs TO traceq_worker")
    op.execute("GRANT SELECT, UPDATE (reserved_usd, spent_usd) ON upload_budget TO traceq_worker")
    for table in _WORKER_INSERT_TABLES:
        op.execute(f"GRANT SELECT, INSERT ON {table} TO traceq_worker")

    op.execute(f"""
        CREATE FUNCTION reap_stale_queued_uploads(
            older_than interval DEFAULT interval '10 minutes'
        )
        RETURNS TABLE (
            id bigint,
            at timestamptz,
            equipment text,
            rev integer,
            sha256 text,
            size_bytes integer,
            pages integer,
            status text,
            reserved_usd numeric,
            cost_usd numeric,
            run_id text,
            message text,
            started_at timestamptz,
            finished_at timestamptz,
            subject text,
            issuer text,
            name text,
            elapsed_seconds double precision
        )
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $f$
        #variable_conflict use_column
        DECLARE
            unserved_msg CONSTANT text := '{_UNSERVED_MESSAGE}';
            released_sum numeric := 0;
            rec record;
        BEGIN
            IF older_than IS NULL OR older_than < interval '10 minutes' THEN
                RAISE EXCEPTION 'older_than must be at least 10 minutes';
            END IF;
            IF NOT pg_try_advisory_xact_lock(30034, 0) THEN
                RETURN;
            END IF;
            FOR rec IN
                SELECT j.id
                FROM public.upload_jobs j
                WHERE j.status = 'queued'
                  AND j.at < clock_timestamp() - older_than
                ORDER BY j.id
                FOR UPDATE
            LOOP
                UPDATE public.upload_jobs j
                SET status = 'failed',
                    cost_usd = 0,
                    message = unserved_msg,
                    finished_at = clock_timestamp()
                WHERE j.id = rec.id
                RETURNING
                    j.id, j.at, j.equipment, j.rev, j.sha256, j.size_bytes, j.pages,
                    j.status, j.reserved_usd, j.cost_usd, j.run_id, j.message,
                    j.started_at, j.finished_at, j.subject, j.issuer, j.name,
                    COALESCE(
                        EXTRACT(EPOCH FROM (clock_timestamp() - j.started_at)), 0
                    )::double precision AS elapsed_seconds
                INTO
                    id, at, equipment, rev, sha256, size_bytes, pages,
                    status, reserved_usd, cost_usd, run_id, message,
                    started_at, finished_at, subject, issuer, name,
                    elapsed_seconds;
                released_sum := released_sum + reserved_usd;
                INSERT INTO public.audit_trail (
                    subject, issuer, name, action, record_type, record_id, old_value, new_value
                ) VALUES (
                    'system:upload-worker',
                    'traceq',
                    'traceq upload worker',
                    'draft upload cancelled',
                    'upload_job',
                    id::text,
                    jsonb_build_object('status', 'queued'),
                    jsonb_build_object(
                        'status', 'failed',
                        'equipment', equipment,
                        'rev', rev,
                        'cost_usd', '0.000000',
                        'reserved_usd', reserved_usd::text,
                        'message', unserved_msg
                    )
                );
                RETURN NEXT;
            END LOOP;
            IF released_sum > 0 THEN
                UPDATE public.upload_budget
                SET reserved_usd = reserved_usd - released_sum
                WHERE id = 1;
            END IF;
        END
        $f$
    """)
    op.execute("REVOKE ALL ON FUNCTION reap_stale_queued_uploads(interval) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION reap_stale_queued_uploads(interval) TO traceq_app")


def downgrade() -> None:
    op.execute("DROP FUNCTION reap_stale_queued_uploads(interval)")
    for table in _WORKER_INSERT_TABLES:
        op.execute(f"REVOKE ALL ON {table} FROM traceq_worker")
    op.execute("REVOKE ALL ON upload_budget FROM traceq_worker")
    op.execute("REVOKE ALL ON upload_jobs FROM traceq_worker")
    op.execute("REVOKE USAGE ON SCHEMA public FROM traceq_worker")

    op.execute("GRANT UPDATE ON upload_jobs TO traceq_app")
    op.execute("REVOKE UPDATE ON upload_budget FROM traceq_app")
    op.execute("GRANT UPDATE (reserved_usd, spent_usd) ON upload_budget TO traceq_app")

    op.execute("ALTER TABLE upload_jobs DROP CONSTRAINT upload_jobs_run_id_equipment_fkey")
    op.execute("ALTER TABLE imported_runs DROP CONSTRAINT imported_runs_run_id_equipment_unique")
