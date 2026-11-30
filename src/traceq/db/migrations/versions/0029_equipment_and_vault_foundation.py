"""Equipment registry, reference Vault documents, upload job_kind, and user cancel (#509).

Part of Epic #508 (Zero-Data Equipment Onboarding):
- ``equipment`` & ``equipment_events``: append-only Equipment registration and Reason-for-Change
  metadata history, readable and insertable by ``traceq_app`` and ``traceq_worker``.
- ``vault_documents``: append-only reference document revisions per Equipment (``born_digital``,
  ``scan``, ``xlsx``), readable and insertable by ``traceq_app`` and ``traceq_worker``.
- ``upload_jobs.job_kind``: distinguishes ``draft_upload`` from ``vault_analysis`` jobs, pinned
  immutable by ``upload_jobs_forward_only()``, with ``upload_jobs_live_rev`` scoped per
  ``(equipment, job_kind, rev)``.
- ``cancel_queued_upload``: ``SECURITY DEFINER`` function owned by ``traceq_owner`` (``EXECUTE``
  granted to ``traceq_app``) allowing an uploader to cancel only their own still-``queued`` job,
  releasing its budget reservation and recording an Audit Trail entry atomically.
"""

from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

_APPEND_ONLY_TABLES = (
    "equipment",
    "equipment_events",
    "vault_documents",
)

_FORWARD_ONLY_0025 = """
    CREATE OR REPLACE FUNCTION upload_jobs_forward_only() RETURNS trigger LANGUAGE plpgsql AS $f$
    BEGIN
        IF (OLD.status, NEW.status) NOT IN (
            ('queued', 'queued'), ('queued', 'running'), ('queued', 'failed'),
            ('running', 'running'), ('running', 'succeeded'), ('running', 'failed'),
            ('succeeded', 'succeeded'), ('failed', 'failed')
        ) THEN
            RAISE EXCEPTION 'an upload job does not move from % to %', OLD.status, NEW.status;
        END IF;
        IF NEW.id <> OLD.id OR NEW.equipment <> OLD.equipment OR NEW.rev <> OLD.rev
           OR NEW.sha256 <> OLD.sha256 OR NEW.subject <> OLD.subject
           OR NEW.issuer <> OLD.issuer OR NEW.reserved_usd <> OLD.reserved_usd THEN
            RAISE EXCEPTION 'what an upload job holds does not change';
        END IF;
        RETURN NEW;
    END
    $f$
"""

_FORWARD_ONLY_0029 = """
    CREATE OR REPLACE FUNCTION upload_jobs_forward_only() RETURNS trigger LANGUAGE plpgsql
    SET search_path = pg_catalog, public, pg_temp AS $f$
    BEGIN
        IF (OLD.status, NEW.status) NOT IN (
            ('queued', 'queued'), ('queued', 'running'), ('queued', 'failed'),
            ('running', 'running'), ('running', 'succeeded'), ('running', 'failed'),
            ('succeeded', 'succeeded'), ('failed', 'failed')
        ) THEN
            RAISE EXCEPTION 'an upload job does not move from % to %', OLD.status, NEW.status;
        END IF;
        IF NEW.id <> OLD.id OR NEW.equipment <> OLD.equipment OR NEW.rev <> OLD.rev
           OR NEW.sha256 <> OLD.sha256 OR NEW.subject <> OLD.subject
           OR NEW.issuer <> OLD.issuer OR NEW.reserved_usd <> OLD.reserved_usd
           OR NEW.job_kind <> OLD.job_kind THEN
            RAISE EXCEPTION 'what an upload job holds does not change';
        END IF;
        RETURN NEW;
    END
    $f$
"""


def upgrade() -> None:
    op.execute("""
        CREATE TABLE equipment (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            tag text NOT NULL UNIQUE CHECK (tag ~ '^[A-Z0-9][A-Z0-9_-]{1,31}$'),
            at timestamptz NOT NULL DEFAULT clock_timestamp(),
            subject text NOT NULL,
            issuer text NOT NULL,
            name text NOT NULL
        )
    """)
    op.execute("CREATE UNIQUE INDEX equipment_lower_tag_idx ON equipment (lower(tag))")

    op.execute("""
        CREATE TABLE equipment_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            equipment_id bigint NOT NULL REFERENCES equipment (id),
            name text NOT NULL CHECK (btrim(name) <> ''),
            category text CHECK (category IS NULL OR btrim(category) <> ''),
            notes text CHECK (notes IS NULL OR btrim(notes) <> ''),
            reason text CHECK (reason IS NULL OR btrim(reason) <> ''),
            at timestamptz NOT NULL DEFAULT clock_timestamp(),
            subject text NOT NULL,
            issuer text NOT NULL,
            actor_name text NOT NULL
        )
    """)
    op.execute(
        "CREATE INDEX equipment_events_equipment_idx ON equipment_events (equipment_id, id DESC)"
    )
    op.execute("""
        CREATE FUNCTION equipment_events_reason_check() RETURNS trigger LANGUAGE plpgsql
        SET search_path = pg_catalog, public, pg_temp AS $f$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM public.equipment_events e WHERE e.equipment_id = NEW.equipment_id
            ) THEN
                IF NEW.reason IS NULL OR btrim(NEW.reason) = '' THEN
                    RAISE EXCEPTION
                        'updating Equipment metadata requires a non-blank Reason for Change';
                END IF;
            ELSE
                IF NEW.reason IS NOT NULL THEN
                    RAISE EXCEPTION 'initial Equipment registration event must have reason IS NULL';
                END IF;
            END IF;
            RETURN NEW;
        END
        $f$
    """)
    op.execute("""
        CREATE TRIGGER equipment_events_reason
        BEFORE INSERT ON equipment_events
        FOR EACH ROW EXECUTE FUNCTION equipment_events_reason_check()
    """)

    op.execute("""
        CREATE TABLE vault_documents (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            equipment text NOT NULL CHECK (equipment ~ '^[A-Z0-9][A-Z0-9_-]{1,31}$'),
            doc_id text NOT NULL CHECK (doc_id ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$'),
            rev integer NOT NULL CHECK (rev >= 0),
            doc_type text NOT NULL CHECK (btrim(doc_type) <> ''),
            format text NOT NULL CHECK (format IN ('born_digital', 'scan', 'xlsx')),
            language text NOT NULL CHECK (language IN ('id', 'en')),
            scope text NOT NULL DEFAULT 'equipment'
                CHECK (scope IN ('equipment', 'site') AND equipment IS NOT NULL),
            sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
            size_bytes integer NOT NULL CHECK (size_bytes > 0),
            pages integer NOT NULL CHECK (pages > 0),
            at timestamptz NOT NULL DEFAULT clock_timestamp(),
            subject text NOT NULL,
            issuer text NOT NULL,
            name text NOT NULL,
            UNIQUE (equipment, doc_id, rev)
        )
    """)
    op.execute("CREATE INDEX vault_documents_equipment_idx ON vault_documents (equipment)")

    for table in _APPEND_ONLY_TABLES:
        op.execute(f"""
            CREATE TRIGGER {table}_clock BEFORE INSERT ON {table}
            FOR EACH ROW EXECUTE FUNCTION stamp_database_clock()
        """)
        op.execute(f"""
            CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION refuse_change()
        """)
        op.execute(f"""
            CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION refuse_change()
        """)
        op.execute(f"REVOKE ALL ON {table} FROM PUBLIC")
        op.execute(f"REVOKE ALL ON SEQUENCE {table}_id_seq FROM PUBLIC")
        op.execute(f"GRANT SELECT, INSERT ON {table} TO traceq_app, traceq_worker")
        op.execute(f"GRANT USAGE, SELECT ON SEQUENCE {table}_id_seq TO traceq_app, traceq_worker")

    op.execute("""
        ALTER TABLE upload_jobs
            ADD COLUMN job_kind text NOT NULL DEFAULT 'draft_upload'
            CONSTRAINT upload_jobs_job_kind_check
                CHECK (job_kind IN ('draft_upload', 'vault_analysis'))
    """)
    op.execute("DROP INDEX upload_jobs_live_rev")
    op.execute(
        "CREATE UNIQUE INDEX upload_jobs_live_rev ON upload_jobs (equipment, job_kind, rev)"
        " WHERE status <> 'failed'"
    )
    op.execute("CREATE INDEX upload_jobs_equipment_kind_idx ON upload_jobs (equipment, job_kind)")
    op.execute(_FORWARD_ONLY_0029)

    op.execute("""
        CREATE FUNCTION cancel_queued_upload(
            p_job_id bigint,
            p_subject text,
            p_issuer text,
            p_name text
        )
        RETURNS TABLE (
            id bigint,
            at timestamptz,
            equipment text,
            rev integer,
            job_kind text,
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
            cancel_msg CONSTANT text := 'cancelled by user';
            rec record;
            v_reserved numeric;
        BEGIN
            IF p_job_id IS NULL
               OR p_subject IS NULL OR btrim(p_subject) = ''
               OR p_issuer IS NULL OR btrim(p_issuer) = ''
               OR p_name IS NULL OR btrim(p_name) = '' THEN
                RAISE EXCEPTION 'cancel_queued_upload requires job_id and actor identity'
                    USING ERRCODE = '22023';
            END IF;

            SELECT j.*
            INTO rec
            FROM public.upload_jobs j
            WHERE j.id = p_job_id
            FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'upload job % does not exist', p_job_id
                    USING ERRCODE = 'P0002';
            END IF;

            IF (rec.subject, rec.issuer) <> (p_subject, p_issuer) THEN
                RAISE EXCEPTION 'upload job % belongs to another user', p_job_id
                    USING ERRCODE = '42501';
            END IF;

            IF rec.status <> 'queued' THEN
                RAISE EXCEPTION 'upload job % is % and can no longer be cancelled',
                    p_job_id, rec.status
                    USING ERRCODE = '22023';
            END IF;

            v_reserved := rec.reserved_usd;

            UPDATE public.upload_jobs j
            SET status = 'failed',
                cost_usd = 0,
                message = cancel_msg,
                finished_at = clock_timestamp()
            WHERE j.id = p_job_id
            RETURNING
                j.id, j.at, j.equipment, j.rev, j.job_kind, j.sha256, j.size_bytes, j.pages,
                j.status, j.reserved_usd, j.cost_usd, j.run_id, j.message,
                j.started_at, j.finished_at, j.subject, j.issuer, j.name,
                COALESCE(
                    EXTRACT(EPOCH FROM (clock_timestamp() - j.started_at)), 0
                )::double precision AS elapsed_seconds
            INTO
                id, at, equipment, rev, job_kind, sha256, size_bytes, pages,
                status, reserved_usd, cost_usd, run_id, message,
                started_at, finished_at, subject, issuer, name,
                elapsed_seconds;

            IF v_reserved > 0 THEN
                UPDATE public.upload_budget
                SET reserved_usd = public.upload_budget.reserved_usd - v_reserved
                WHERE public.upload_budget.id = 1;
            END IF;

            INSERT INTO public.audit_trail (
                subject, issuer, name, action, record_type, record_id, old_value, new_value
            ) VALUES (
                p_subject,
                p_issuer,
                p_name,
                'upload job cancelled',
                'upload_job',
                p_job_id::text,
                jsonb_build_object('status', 'queued'),
                jsonb_build_object(
                    'status', 'failed',
                    'equipment', rec.equipment,
                    'rev', rec.rev,
                    'job_kind', rec.job_kind,
                    'cost_usd', '0.000000',
                    'reserved_usd', v_reserved::text,
                    'message', cancel_msg
                )
            );

            RETURN NEXT;
        END
        $f$
    """)
    op.execute("REVOKE ALL ON FUNCTION cancel_queued_upload(bigint, text, text, text) FROM PUBLIC")
    op.execute(
        "GRANT EXECUTE ON FUNCTION cancel_queued_upload(bigint, text, text, text) TO traceq_app"
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION cancel_queued_upload(bigint, text, text, text)")

    op.execute("""
        DO $d$
        BEGIN
            IF EXISTS (
                SELECT 1
                FROM public.upload_jobs
                WHERE status <> 'failed'
                GROUP BY equipment, rev
                HAVING count(*) > 1
            ) THEN
                RAISE EXCEPTION
                    'non-failed upload jobs share (equipment, rev) across job_kind: '
                    'migration 0029 does not go down while they do';
            END IF;
        END
        $d$
    """)
    op.execute(_FORWARD_ONLY_0025)
    op.execute("DROP INDEX upload_jobs_equipment_kind_idx")
    op.execute("DROP INDEX upload_jobs_live_rev")
    op.execute(
        "CREATE UNIQUE INDEX upload_jobs_live_rev ON upload_jobs (equipment, rev)"
        " WHERE status <> 'failed'"
    )
    op.execute("ALTER TABLE upload_jobs DROP COLUMN job_kind")

    op.execute("DROP TABLE vault_documents")
    op.execute("DROP TABLE equipment_events")
    op.execute("DROP FUNCTION equipment_events_reason_check()")
    op.execute("DROP TABLE equipment")
