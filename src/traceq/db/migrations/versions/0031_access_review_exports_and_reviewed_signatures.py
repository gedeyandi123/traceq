"""Extend report_exports and electronic_signatures for access_review / reviewed (#547).

Part of #543 (ADR 0007 Phase 3, Slice 2):
- Allows ``report_kind = 'access_review'`` in ``public.report_exports`` with
  ``round_id IS NULL AND execution_id IS NULL``, plus partial index on ``(at DESC, id DESC)``.
- Allows ``record_type = 'access_review'`` and ``signature_meaning = 'reviewed'`` in
  ``public.electronic_signatures`` linked via ``report_export_id`` (Exclusive Arc stays 4 FKs).
- Updates ``public.verify_electronic_signature_target()`` for ``report_kind = 'access_review'``.
"""

from alembic import op

revision = "0031"
down_revision = "0030"
branch_labels = None
depends_on = None

_VERIFY_FN_0031 = """
    CREATE OR REPLACE FUNCTION public.verify_electronic_signature_target()
    RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog, public, pg_temp
    AS $f$
    DECLARE
        v_match boolean := false;
    BEGIN
        IF NEW.record_type = 'protocol_submission' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.protocol_events
                WHERE id = NEW.protocol_event_id
                  AND event = 'submitted'
                  AND subject = NEW.signer_subject
                  AND issuer = NEW.signer_issuer
            ) INTO v_match;
        ELSIF NEW.record_type = 'protocol_approval' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.protocol_events
                WHERE id = NEW.protocol_event_id
                  AND event = 'approved'
                  AND subject = NEW.signer_subject
                  AND issuer = NEW.signer_issuer
            ) INTO v_match;
        ELSIF NEW.record_type = 'deviation_closure' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.execution_deviation_events
                WHERE id = NEW.deviation_event_id
                  AND event = 'closed'
                  AND subject = NEW.signer_subject
                  AND issuer = NEW.signer_issuer
            ) INTO v_match;
        ELSIF NEW.record_type = 'witness_confirmation' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.execution_witness_confirmations
                WHERE id = NEW.witness_confirmation_id
                  AND witness_subject = NEW.signer_subject
                  AND witness_issuer = NEW.signer_issuer
            ) INTO v_match;
        ELSIF NEW.record_type = 'qualification_report' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.report_exports
                WHERE id = NEW.report_export_id
                  AND report_kind = 'qualification'
                  AND subject = NEW.signer_subject
                  AND issuer = NEW.signer_issuer
            ) INTO v_match;
        ELSIF NEW.record_type = 'access_review' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.report_exports
                WHERE id = NEW.report_export_id
                  AND report_kind = 'access_review'
                  AND subject = NEW.signer_subject
                  AND issuer = NEW.signer_issuer
            ) INTO v_match;
        END IF;

        IF NOT v_match THEN
            RAISE EXCEPTION
                'electronic_signature target mismatch for record_type %',
                NEW.record_type
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END
    $f$
"""

_VERIFY_FN_0018 = """
    CREATE OR REPLACE FUNCTION public.verify_electronic_signature_target()
    RETURNS trigger
    LANGUAGE plpgsql
    SET search_path = pg_catalog, public, pg_temp
    AS $f$
    DECLARE
        v_match boolean := false;
    BEGIN
        IF NEW.record_type = 'protocol_submission' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.protocol_events
                WHERE id = NEW.protocol_event_id
                  AND event = 'submitted'
                  AND subject = NEW.signer_subject
                  AND issuer = NEW.signer_issuer
            ) INTO v_match;
        ELSIF NEW.record_type = 'protocol_approval' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.protocol_events
                WHERE id = NEW.protocol_event_id
                  AND event = 'approved'
                  AND subject = NEW.signer_subject
                  AND issuer = NEW.signer_issuer
            ) INTO v_match;
        ELSIF NEW.record_type = 'deviation_closure' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.execution_deviation_events
                WHERE id = NEW.deviation_event_id
                  AND event = 'closed'
                  AND subject = NEW.signer_subject
                  AND issuer = NEW.signer_issuer
            ) INTO v_match;
        ELSIF NEW.record_type = 'witness_confirmation' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.execution_witness_confirmations
                WHERE id = NEW.witness_confirmation_id
                  AND witness_subject = NEW.signer_subject
                  AND witness_issuer = NEW.signer_issuer
            ) INTO v_match;
        ELSIF NEW.record_type = 'qualification_report' THEN
            SELECT EXISTS (
                SELECT 1 FROM public.report_exports
                WHERE id = NEW.report_export_id
                  AND report_kind = 'qualification'
                  AND subject = NEW.signer_subject
                  AND issuer = NEW.signer_issuer
            ) INTO v_match;
        END IF;

        IF NOT v_match THEN
            RAISE EXCEPTION
                'electronic_signature target mismatch for record_type %',
                NEW.record_type
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END
    $f$
"""


def upgrade() -> None:
    op.execute("""
        ALTER TABLE public.report_exports
            DROP CONSTRAINT report_exports_kind_target_check,
            DROP CONSTRAINT report_exports_report_kind_check,
            ADD CONSTRAINT report_exports_report_kind_check
                CHECK (report_kind IN ('pre_review', 'qualification', 'access_review')),
            ADD CONSTRAINT report_exports_kind_target_check
                CHECK (
                    (report_kind = 'pre_review' AND round_id IS NOT NULL AND execution_id IS NULL)
                    OR (report_kind = 'qualification' AND execution_id IS NOT NULL)
                    OR (report_kind = 'access_review' AND round_id IS NULL AND execution_id IS NULL)
                )
    """)
    op.execute(
        "CREATE INDEX report_exports_access_review_at_idx"
        " ON public.report_exports (at DESC, id DESC)"
        " WHERE report_kind = 'access_review'"
    )

    op.execute("""
        ALTER TABLE public.electronic_signatures
            DROP CONSTRAINT electronic_signatures_record_type_meaning_check,
            DROP CONSTRAINT electronic_signatures_record_type_target_check,
            DROP CONSTRAINT electronic_signatures_signature_meaning_check,
            DROP CONSTRAINT electronic_signatures_record_type_check,
            ADD CONSTRAINT electronic_signatures_record_type_check CHECK (
                record_type IN (
                    'protocol_submission',
                    'protocol_approval',
                    'deviation_closure',
                    'witness_confirmation',
                    'qualification_report',
                    'access_review'
                )
            ),
            ADD CONSTRAINT electronic_signatures_signature_meaning_check CHECK (
                signature_meaning IN ('prepared', 'approved', 'witnessed', 'reviewed')
            ),
            ADD CONSTRAINT electronic_signatures_record_type_target_check CHECK (
                (
                    record_type IN ('protocol_submission', 'protocol_approval')
                    AND protocol_event_id IS NOT NULL
                )
                OR (record_type = 'deviation_closure' AND deviation_event_id IS NOT NULL)
                OR (record_type = 'witness_confirmation' AND witness_confirmation_id IS NOT NULL)
                OR (
                    record_type IN ('qualification_report', 'access_review')
                    AND report_export_id IS NOT NULL
                )
            ),
            ADD CONSTRAINT electronic_signatures_record_type_meaning_check CHECK (
                (record_type = 'protocol_submission' AND signature_meaning = 'prepared')
                OR (
                    record_type IN (
                        'protocol_approval',
                        'deviation_closure',
                        'qualification_report'
                    )
                    AND signature_meaning = 'approved'
                )
                OR (record_type = 'witness_confirmation' AND signature_meaning = 'witnessed')
                OR (record_type = 'access_review' AND signature_meaning = 'reviewed')
            )
    """)

    op.execute(_VERIFY_FN_0031)


def downgrade() -> None:
    op.execute(_VERIFY_FN_0018)

    op.execute("""
        ALTER TABLE public.electronic_signatures
            DROP CONSTRAINT electronic_signatures_record_type_meaning_check,
            DROP CONSTRAINT electronic_signatures_record_type_target_check,
            DROP CONSTRAINT electronic_signatures_signature_meaning_check,
            DROP CONSTRAINT electronic_signatures_record_type_check,
            ADD CONSTRAINT electronic_signatures_record_type_check CHECK (
                record_type IN (
                    'protocol_submission',
                    'protocol_approval',
                    'deviation_closure',
                    'witness_confirmation',
                    'qualification_report'
                )
            ),
            ADD CONSTRAINT electronic_signatures_signature_meaning_check CHECK (
                signature_meaning IN ('prepared', 'approved', 'witnessed')
            ),
            ADD CONSTRAINT electronic_signatures_record_type_target_check CHECK (
                (
                    record_type IN ('protocol_submission', 'protocol_approval')
                    AND protocol_event_id IS NOT NULL
                )
                OR (record_type = 'deviation_closure' AND deviation_event_id IS NOT NULL)
                OR (record_type = 'witness_confirmation' AND witness_confirmation_id IS NOT NULL)
                OR (record_type = 'qualification_report' AND report_export_id IS NOT NULL)
            ),
            ADD CONSTRAINT electronic_signatures_record_type_meaning_check CHECK (
                (record_type = 'protocol_submission' AND signature_meaning = 'prepared')
                OR (
                    record_type IN (
                        'protocol_approval',
                        'deviation_closure',
                        'qualification_report'
                    )
                    AND signature_meaning = 'approved'
                )
                OR (record_type = 'witness_confirmation' AND signature_meaning = 'witnessed')
            )
    """)

    op.execute("DROP INDEX public.report_exports_access_review_at_idx")
    op.execute("""
        ALTER TABLE public.report_exports
            DROP CONSTRAINT report_exports_kind_target_check,
            DROP CONSTRAINT report_exports_report_kind_check,
            ADD CONSTRAINT report_exports_report_kind_check
                CHECK (report_kind IN ('pre_review', 'qualification')),
            ADD CONSTRAINT report_exports_kind_target_check
                CHECK (
                    (report_kind = 'pre_review' AND round_id IS NOT NULL AND execution_id IS NULL)
                    OR (report_kind = 'qualification' AND execution_id IS NOT NULL)
                )
    """)
