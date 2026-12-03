"""Plant deployment hardening: shared Postgres rate-limit table/function & registry indexes.

Part of #544, ticket #555 (Slice 1):
- Creates ``public.upload_rate_limits`` (``fillfactor = 70``) with zero direct table privileges
  for ``traceq_app``, ``traceq_worker``, and ``traceq_auditor``.
- Creates ``SECURITY DEFINER`` function ``public.check_upload_rate_limit(...)`` owned by
  ``traceq_owner`` with pinned ``search_path = pg_catalog, public, pg_temp`` and ``EXECUTE``
  granted exclusively to ``traceq_app``.
- Adds 7 non-redundant composite/partial indexes supporting ``list_equipment`` SQL pushdowns.
"""

from alembic import op

revision = "0033"
down_revision = "0032"
branch_labels = None
depends_on = None

_REGISTRY_INDEXES: tuple[tuple[str, str], ...] = (
    (
        "review_round_events_round_id_desc_idx",
        "ON public.review_round_events (round_id, id DESC)",
    ),
    (
        "review_rounds_equipment_round_desc_idx",
        "ON public.review_rounds (equipment, round_number DESC, id DESC)",
    ),
    (
        "protocol_events_protocol_id_desc_idx",
        "ON public.protocol_events (protocol_id, id DESC)",
    ),
    (
        "assembled_protocols_equipment_id_desc_idx",
        "ON public.assembled_protocols (equipment, id DESC)",
    ),
    (
        "execution_events_execution_id_desc_idx",
        "ON public.execution_events (execution_id, id DESC)",
    ),
    (
        "execution_deviation_events_deviation_id_desc_idx",
        "ON public.execution_deviation_events (deviation_id, id DESC)",
    ),
    (
        "report_exports_qual_execution_id_desc_idx",
        "ON public.report_exports (execution_id, id DESC) WHERE report_kind = 'qualification'",
    ),
)

_FN_SIG = (
    "public.check_upload_rate_limit("
    "text, text, integer, double precision, timestamptz, double precision, integer)"
)


def upgrade() -> None:
    op.execute("""
        CREATE TABLE public.upload_rate_limits (
            issuer text NOT NULL,
            subject text NOT NULL,
            hits timestamptz[] NOT NULL,
            updated_at timestamptz NOT NULL,
            PRIMARY KEY (issuer, subject)
        ) WITH (fillfactor = 70)
    """)
    op.execute(
        "CREATE INDEX upload_rate_limits_updated_at_idx ON public.upload_rate_limits (updated_at)"
    )
    op.execute("REVOKE ALL ON public.upload_rate_limits FROM PUBLIC")
    op.execute(
        "REVOKE ALL ON public.upload_rate_limits FROM traceq_app, traceq_worker, traceq_auditor"
    )

    op.execute("""
        CREATE FUNCTION public.check_upload_rate_limit(
            p_issuer text,
            p_subject text,
            p_limit integer,
            p_window_seconds double precision,
            p_now timestamptz DEFAULT NULL,
            p_cleanup_after_seconds double precision DEFAULT 3600.0,
            p_cleanup_batch integer DEFAULT 100
        )
        RETURNS integer
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = pg_catalog, public, pg_temp
        AS $f$
        DECLARE
            v_now timestamptz;
            v_window interval;
            v_cutoff timestamptz;
            v_hits timestamptz[];
            v_active timestamptz[];
            v_retry_after integer;
        BEGIN
            IF p_issuer IS NULL OR p_subject IS NULL THEN
                RAISE EXCEPTION 'issuer and subject must not be null';
            END IF;
            IF p_limit IS NULL OR p_limit < 1 THEN
                RAISE EXCEPTION 'p_limit must be >= 1';
            END IF;
            IF p_window_seconds IS NULL
                OR NOT (p_window_seconds > 0 AND p_window_seconds < 'infinity'::double precision)
            THEN
                RAISE EXCEPTION 'p_window_seconds must be finite and > 0';
            END IF;
            IF p_cleanup_after_seconds IS NULL
                OR NOT (
                    p_cleanup_after_seconds >= 0
                    AND p_cleanup_after_seconds < 'infinity'::double precision
                )
            THEN
                RAISE EXCEPTION 'p_cleanup_after_seconds must be finite and >= 0';
            END IF;
            IF p_cleanup_batch IS NULL OR p_cleanup_batch < 0 THEN
                RAISE EXCEPTION 'p_cleanup_batch must be >= 0';
            END IF;

            v_now := COALESCE(p_now, pg_catalog.clock_timestamp());
            v_window := pg_catalog.make_interval(secs => p_window_seconds);
            v_cutoff := v_now - v_window;

            LOOP
                INSERT INTO public.upload_rate_limits (issuer, subject, hits, updated_at)
                VALUES (p_issuer, p_subject, '{}'::timestamptz[], v_now)
                ON CONFLICT (issuer, subject) DO NOTHING;

                SELECT r.hits
                INTO v_hits
                FROM public.upload_rate_limits r
                WHERE r.issuer = p_issuer
                  AND r.subject = p_subject
                FOR UPDATE;

                EXIT WHEN FOUND;
            END LOOP;

            SELECT COALESCE(pg_catalog.array_agg(h ORDER BY h ASC), '{}'::timestamptz[])
            INTO v_active
            FROM pg_catalog.unnest(v_hits) AS t(h)
            WHERE h > v_cutoff;

            IF pg_catalog.cardinality(v_active) >= p_limit THEN
                v_retry_after := GREATEST(
                    1,
                    pg_catalog.ceil(
                        EXTRACT(EPOCH FROM (v_active[1] + v_window - v_now))
                    )::integer
                );
                RETURN v_retry_after;
            END IF;

            UPDATE public.upload_rate_limits
            SET hits = pg_catalog.array_append(v_active, v_now),
                updated_at = v_now
            WHERE issuer = p_issuer
              AND subject = p_subject;

            IF p_cleanup_batch > 0 THEN
                DELETE FROM public.upload_rate_limits
                WHERE ctid IN (
                    SELECT ctid
                    FROM public.upload_rate_limits
                    WHERE updated_at < v_now - pg_catalog.make_interval(
                        secs => GREATEST(p_cleanup_after_seconds, p_window_seconds)
                    )
                    ORDER BY updated_at
                    LIMIT p_cleanup_batch
                    FOR UPDATE SKIP LOCKED
                );
            END IF;

            RETURN NULL;
        END
        $f$
    """)
    op.execute(
        f"REVOKE ALL ON FUNCTION {_FN_SIG} FROM PUBLIC, traceq_app, traceq_worker, traceq_auditor"
    )
    op.execute(f"GRANT EXECUTE ON FUNCTION {_FN_SIG} TO traceq_app")

    for name, definition in _REGISTRY_INDEXES:
        op.execute(f"CREATE INDEX {name} {definition}")


def downgrade() -> None:
    for name, _definition in reversed(_REGISTRY_INDEXES):
        op.execute(f"DROP INDEX public.{name}")
    op.execute(f"DROP FUNCTION {_FN_SIG}")
    op.execute("DROP TABLE public.upload_rate_limits")
