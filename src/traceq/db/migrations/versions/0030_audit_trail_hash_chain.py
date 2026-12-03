"""Audit Trail hash chain, chain head state, role observations, and reaper deadlock fix (#545).

Part of #543 (ADR 0007 Phase 3, Slice 1a):
- Adds ``chain_seq``, ``prev_hash``, ``entry_hash``, and ``hash_scheme_version`` to
  ``public.audit_trail``, backfills existing rows in ``ORDER BY id ASC`` in a single
  transaction, and attaches ``BEFORE INSERT`` trigger ``audit_trail_hash_chain``.
- Creates single-row state table ``public.audit_trail_chain_head`` with zero privileges for
  ``traceq_app``, ``traceq_worker``, and ``traceq_auditor`` and ``refuse_change()`` on
  ``DELETE``/``TRUNCATE``.
- Grants read-only ``SELECT`` on ``public.audit_trail`` to ``traceq_auditor``.
- Creates append-only ``public.principal_role_observations`` for JWT role-claim snapshots.
- Updates ``public.reap_stale_queued_uploads(interval)`` so ``public.upload_budget`` is updated
  before any ``INSERT INTO public.audit_trail`` (preserving the leaf-lock invariant).
"""

from alembic import op

revision = "0030"
down_revision = "0029"
branch_labels = None
depends_on = None

_UNSERVED_MESSAGE = (
    "uploads are not turned on on this server, so nothing would ever run this one; upload it"
    " again where uploads are on"
)

_REAP_0027 = f"""
    CREATE OR REPLACE FUNCTION public.reap_stale_queued_uploads(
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
"""

_REAP_0030 = f"""
    CREATE OR REPLACE FUNCTION public.reap_stale_queued_uploads(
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
        reaped_ids bigint[] := '{{}}'::bigint[];
        rec record;
    BEGIN
        IF older_than IS NULL OR older_than < interval '10 minutes' THEN
            RAISE EXCEPTION 'older_than must be at least 10 minutes';
        END IF;
        IF NOT pg_catalog.pg_try_advisory_xact_lock(30034, 0) THEN
            RETURN;
        END IF;

        -- Phase 1: lock and update all stale upload_jobs rows in id order.
        FOR rec IN
            SELECT j.id, j.reserved_usd
            FROM public.upload_jobs j
            WHERE j.status = 'queued'
              AND j.at < pg_catalog.clock_timestamp() - older_than
            ORDER BY j.id
            FOR UPDATE
        LOOP
            UPDATE public.upload_jobs j
            SET status = 'failed',
                cost_usd = 0,
                message = unserved_msg,
                finished_at = pg_catalog.clock_timestamp()
            WHERE j.id = rec.id;
            released_sum := released_sum + rec.reserved_usd;
            reaped_ids := pg_catalog.array_append(reaped_ids, rec.id);
        END LOOP;

        IF pg_catalog.cardinality(reaped_ids) = 0 THEN
            RETURN;
        END IF;

        -- Phase 2: release upload_budget BEFORE any audit_trail insert (leaf-lock invariant).
        IF released_sum > 0 THEN
            UPDATE public.upload_budget
            SET reserved_usd = public.upload_budget.reserved_usd - released_sum
            WHERE public.upload_budget.id = 1;
        END IF;

        -- Phase 3: append audit_trail entries (acquires audit_trail_chain_head leaf lock) and emit.
        FOR rec IN
            SELECT
                j.id, j.at, j.equipment, j.rev, j.sha256, j.size_bytes, j.pages,
                j.status, j.reserved_usd, j.cost_usd, j.run_id, j.message,
                j.started_at, j.finished_at, j.subject, j.issuer, j.name,
                COALESCE(
                    EXTRACT(EPOCH FROM (pg_catalog.clock_timestamp() - j.started_at)), 0
                )::double precision AS elapsed_seconds
            FROM public.upload_jobs j
            WHERE j.id = ANY(reaped_ids)
            ORDER BY j.id
        LOOP
            INSERT INTO public.audit_trail (
                subject, issuer, name, action, record_type, record_id, old_value, new_value
            ) VALUES (
                'system:upload-worker',
                'traceq',
                'traceq upload worker',
                'draft upload cancelled',
                'upload_job',
                rec.id::text,
                pg_catalog.jsonb_build_object('status', 'queued'),
                pg_catalog.jsonb_build_object(
                    'status', 'failed',
                    'equipment', rec.equipment,
                    'rev', rec.rev,
                    'cost_usd', '0.000000',
                    'reserved_usd', rec.reserved_usd::text,
                    'message', unserved_msg
                )
            );
            id := rec.id;
            at := rec.at;
            equipment := rec.equipment;
            rev := rec.rev;
            sha256 := rec.sha256;
            size_bytes := rec.size_bytes;
            pages := rec.pages;
            status := rec.status;
            reserved_usd := rec.reserved_usd;
            cost_usd := rec.cost_usd;
            run_id := rec.run_id;
            message := rec.message;
            started_at := rec.started_at;
            finished_at := rec.finished_at;
            subject := rec.subject;
            issuer := rec.issuer;
            name := rec.name;
            elapsed_seconds := rec.elapsed_seconds;
            RETURN NEXT;
        END LOOP;
    END
    $f$
"""


def upgrade() -> None:
    op.execute("""
        DO $pre$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'traceq_auditor'
            ) THEN
                RAISE EXCEPTION
                    'role traceq_auditor does not exist: run roles.sql / ensure_roles() as admin'
                    ' before migration 0030';
            END IF;
        END
        $pre$
    """)

    # 1. Nullable hash-chain columns on audit_trail before backfill.
    op.execute("""
        ALTER TABLE public.audit_trail
            ADD COLUMN chain_seq bigint,
            ADD COLUMN prev_hash text,
            ADD COLUMN entry_hash text,
            ADD COLUMN hash_scheme_version integer DEFAULT 1
    """)

    # 2. Single-row chain head state table (zero privileges to app/worker/auditor).
    op.execute("""
        CREATE TABLE public.audit_trail_chain_head (
            id integer PRIMARY KEY CHECK (id = 1),
            last_seq bigint NOT NULL CHECK (last_seq >= 0),
            last_entry_id bigint,
            last_hash text NOT NULL CHECK (last_hash ~ '^[0-9a-f]{64}$'),
            updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    op.execute("""
        CREATE TRIGGER audit_trail_chain_head_no_delete
        BEFORE DELETE ON public.audit_trail_chain_head
        FOR EACH ROW EXECUTE FUNCTION public.refuse_change()
    """)
    op.execute("""
        CREATE TRIGGER audit_trail_chain_head_no_truncate
        BEFORE TRUNCATE ON public.audit_trail_chain_head
        FOR EACH STATEMENT EXECUTE FUNCTION public.refuse_change()
    """)
    op.execute("REVOKE ALL ON public.audit_trail_chain_head FROM PUBLIC")
    op.execute(
        "REVOKE ALL ON public.audit_trail_chain_head FROM traceq_app, traceq_worker, traceq_auditor"
    )

    # 3. Canonical v1 hash function shared identically with Python verifier.
    op.execute("""
        CREATE FUNCTION public.compute_audit_trail_entry_hash(
            v_hash_scheme_version integer,
            v_chain_seq bigint,
            v_prev_hash text,
            v_id bigint,
            v_at timestamptz,
            v_subject text,
            v_issuer text,
            v_name text,
            v_action text,
            v_record_type text,
            v_record_id text,
            v_old_value jsonb,
            v_new_value jsonb,
            v_reason text
        )
        RETURNS text
        LANGUAGE plpgsql
        IMMUTABLE
        SET search_path = pg_catalog, public, pg_temp
        AS $f$
        DECLARE
            v_at_utc text;
            v_fields text[];
            v_field text;
            v_payload text := 'v1|';
            v_octet_len integer;
        BEGIN
            IF v_hash_scheme_version IS DISTINCT FROM 1 THEN
                RAISE EXCEPTION
                    'unsupported audit_trail hash_scheme_version: %', v_hash_scheme_version;
            END IF;
            IF v_at IS NULL THEN
                v_at_utc := NULL;
            ELSE
                v_at_utc := pg_catalog.to_char(
                    v_at AT TIME ZONE 'UTC',
                    'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'
                );
            END IF;
            v_fields := ARRAY[
                v_hash_scheme_version::text,
                v_chain_seq::text,
                v_prev_hash,
                v_id::text,
                v_at_utc,
                v_subject,
                v_issuer,
                v_name,
                v_action,
                v_record_type,
                v_record_id,
                v_old_value::text,
                v_new_value::text,
                v_reason
            ];
            FOREACH v_field IN ARRAY v_fields LOOP
                IF v_field IS NULL THEN
                    v_payload := v_payload || 'N|';
                ELSE
                    v_octet_len := pg_catalog.octet_length(pg_catalog.convert_to(v_field, 'UTF8'));
                    v_payload := v_payload || 'S' || v_octet_len::text || ':' || v_field || '|';
                END IF;
            END LOOP;
            RETURN pg_catalog.encode(
                pg_catalog.sha256(pg_catalog.convert_to(v_payload, 'UTF8')),
                'hex'
            );
        END
        $f$
    """)

    # 4. Single-transaction backfill (temporarily disable ONLY audit_trail_append_only).
    op.execute("ALTER TABLE public.audit_trail DISABLE TRIGGER audit_trail_append_only")
    op.execute("""
        DO $backfill$
        DECLARE
            v_seq bigint := 0;
            v_prev_hash text := pg_catalog.repeat('0', 64);
            v_last_id bigint := NULL;
            v_entry_hash text;
            rec record;
        BEGIN
            FOR rec IN
                SELECT
                    a.id, a.at, a.subject, a.issuer, a.name, a.action,
                    a.record_type, a.record_id, a.old_value, a.new_value, a.reason
                FROM public.audit_trail a
                ORDER BY a.id ASC
            LOOP
                v_seq := v_seq + 1;
                v_entry_hash := public.compute_audit_trail_entry_hash(
                    1,
                    v_seq,
                    v_prev_hash,
                    rec.id,
                    rec.at,
                    rec.subject,
                    rec.issuer,
                    rec.name,
                    rec.action,
                    rec.record_type,
                    rec.record_id,
                    rec.old_value,
                    rec.new_value,
                    rec.reason
                );
                UPDATE public.audit_trail
                SET chain_seq = v_seq,
                    prev_hash = v_prev_hash,
                    entry_hash = v_entry_hash,
                    hash_scheme_version = 1
                WHERE id = rec.id;
                v_prev_hash := v_entry_hash;
                v_last_id := rec.id;
            END LOOP;

            INSERT INTO public.audit_trail_chain_head (
                id, last_seq, last_entry_id, last_hash, updated_at
            ) VALUES (
                1, v_seq, v_last_id, v_prev_hash, pg_catalog.clock_timestamp()
            );
        END
        $backfill$
    """)
    op.execute("ALTER TABLE public.audit_trail ENABLE TRIGGER audit_trail_append_only")

    # 5. Enforce NOT NULL, UNIQUE, and CHECK constraints after backfill.
    op.execute("""
        ALTER TABLE public.audit_trail
            ALTER COLUMN chain_seq SET NOT NULL,
            ALTER COLUMN prev_hash SET NOT NULL,
            ALTER COLUMN entry_hash SET NOT NULL,
            ALTER COLUMN hash_scheme_version SET NOT NULL,
            ADD CONSTRAINT audit_trail_chain_seq_key UNIQUE (chain_seq),
            ADD CONSTRAINT audit_trail_chain_seq_check CHECK (chain_seq >= 1),
            ADD CONSTRAINT audit_trail_prev_hash_check CHECK (prev_hash ~ '^[0-9a-f]{64}$'),
            ADD CONSTRAINT audit_trail_entry_hash_check CHECK (entry_hash ~ '^[0-9a-f]{64}$'),
            ADD CONSTRAINT audit_trail_hash_scheme_version_check CHECK (hash_scheme_version >= 1)
    """)

    # 6. BEFORE INSERT trigger sorting strictly after 'audit_trail_clock'.
    op.execute("""
        CREATE FUNCTION public.audit_trail_hash_chain_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $f$
        DECLARE
            v_last_seq bigint;
            v_last_hash text;
            v_next_seq bigint;
        BEGIN
            SELECT h.last_seq, h.last_hash
            INTO STRICT v_last_seq, v_last_hash
            FROM public.audit_trail_chain_head h
            WHERE h.id = 1
            FOR UPDATE;

            -- Re-stamp database clock strictly AFTER acquiring head row lock so `at` and
            -- `chain_seq` are monotonically aligned across concurrent transactions.
            NEW.at := pg_catalog.clock_timestamp();
            v_next_seq := v_last_seq + 1;
            NEW.chain_seq := v_next_seq;
            NEW.prev_hash := v_last_hash;
            NEW.hash_scheme_version := 1;
            NEW.entry_hash := public.compute_audit_trail_entry_hash(
                NEW.hash_scheme_version,
                NEW.chain_seq,
                NEW.prev_hash,
                NEW.id,
                NEW.at,
                NEW.subject,
                NEW.issuer,
                NEW.name,
                NEW.action,
                NEW.record_type,
                NEW.record_id,
                NEW.old_value,
                NEW.new_value,
                NEW.reason
            );

            UPDATE public.audit_trail_chain_head
            SET last_seq = v_next_seq,
                last_entry_id = NEW.id,
                last_hash = NEW.entry_hash,
                updated_at = NEW.at
            WHERE id = 1;

            RETURN NEW;
        END
        $f$
    """)
    op.execute("REVOKE ALL ON FUNCTION public.audit_trail_hash_chain_insert() FROM PUBLIC")
    op.execute("""
        CREATE TRIGGER audit_trail_hash_chain
        BEFORE INSERT ON public.audit_trail
        FOR EACH ROW EXECUTE FUNCTION public.audit_trail_hash_chain_insert()
    """)

    # 7. Read-only grants for traceq_auditor.
    op.execute("GRANT USAGE ON SCHEMA public TO traceq_auditor")
    op.execute("GRANT SELECT ON public.audit_trail TO traceq_auditor")

    # 8. Append-only principal_role_observations table.
    op.execute("""
        CREATE TABLE public.principal_role_observations (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            at timestamptz NOT NULL DEFAULT clock_timestamp(),
            subject text NOT NULL CHECK (btrim(subject) <> ''),
            issuer text NOT NULL CHECK (btrim(issuer) <> ''),
            name text NOT NULL CHECK (btrim(name) <> ''),
            traceq_roles text[] NOT NULL DEFAULT '{}'::text[]
                CHECK (array_position(traceq_roles, NULL) IS NULL),
            other_roles_count integer NOT NULL DEFAULT 0 CHECK (other_roles_count >= 0),
            is_demo boolean NOT NULL DEFAULT false
        )
    """)
    op.execute(
        "CREATE INDEX principal_role_observations_at_idx"
        " ON public.principal_role_observations (at DESC)"
    )
    op.execute(
        "CREATE INDEX principal_role_observations_issuer_subject_at_idx"
        " ON public.principal_role_observations (issuer, subject, at DESC)"
    )
    op.execute("""
        CREATE TRIGGER principal_role_observations_clock
        BEFORE INSERT ON public.principal_role_observations
        FOR EACH ROW EXECUTE FUNCTION public.stamp_database_clock()
    """)
    op.execute("""
        CREATE TRIGGER principal_role_observations_append_only
        BEFORE UPDATE OR DELETE ON public.principal_role_observations
        FOR EACH ROW EXECUTE FUNCTION public.refuse_change()
    """)
    op.execute("""
        CREATE TRIGGER principal_role_observations_no_truncate
        BEFORE TRUNCATE ON public.principal_role_observations
        FOR EACH STATEMENT EXECUTE FUNCTION public.refuse_change()
    """)
    op.execute("REVOKE ALL ON public.principal_role_observations FROM PUBLIC")
    op.execute("REVOKE ALL ON SEQUENCE public.principal_role_observations_id_seq FROM PUBLIC")
    op.execute("GRANT SELECT, INSERT ON public.principal_role_observations TO traceq_app")
    op.execute(
        "GRANT USAGE, SELECT ON SEQUENCE public.principal_role_observations_id_seq TO traceq_app"
    )
    op.execute("GRANT SELECT ON public.principal_role_observations TO traceq_auditor")

    # 9. Leaf-lock fix in reap_stale_queued_uploads().
    op.execute(_REAP_0030)
    op.execute("REVOKE ALL ON FUNCTION public.reap_stale_queued_uploads(interval) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.reap_stale_queued_uploads(interval) TO traceq_app")


def downgrade() -> None:
    op.execute(_REAP_0027)
    op.execute("REVOKE ALL ON FUNCTION public.reap_stale_queued_uploads(interval) FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.reap_stale_queued_uploads(interval) TO traceq_app")

    op.execute("DROP TABLE public.principal_role_observations")

    op.execute("REVOKE SELECT ON public.audit_trail FROM traceq_auditor")
    op.execute("REVOKE USAGE ON SCHEMA public FROM traceq_auditor")

    op.execute("DROP TRIGGER audit_trail_hash_chain ON public.audit_trail")
    op.execute("DROP FUNCTION public.audit_trail_hash_chain_insert()")

    op.execute("""
        ALTER TABLE public.audit_trail
            DROP CONSTRAINT audit_trail_hash_scheme_version_check,
            DROP CONSTRAINT audit_trail_entry_hash_check,
            DROP CONSTRAINT audit_trail_prev_hash_check,
            DROP CONSTRAINT audit_trail_chain_seq_check,
            DROP CONSTRAINT audit_trail_chain_seq_key,
            DROP COLUMN hash_scheme_version,
            DROP COLUMN entry_hash,
            DROP COLUMN prev_hash,
            DROP COLUMN chain_seq
    """)

    op.execute("DROP TABLE public.audit_trail_chain_head")
    op.execute(
        "DROP FUNCTION public.compute_audit_trail_entry_hash("
        "integer, bigint, text, bigint, timestamptz, text, text, text, text, text, text,"
        " jsonb, jsonb, text)"
    )
