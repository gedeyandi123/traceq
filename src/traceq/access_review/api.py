"""HTTP routes for Periodic User-Access Reviews (#547).

No ``from __future__ import annotations``: FastAPI resolves the per-application
``principal`` dependency annotation at definition time.
"""

from collections.abc import Callable, Coroutine
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Engine
from sqlalchemy.orm import Session
from starlette.types import Message

from traceq import audit
from traceq.access_review import engine
from traceq.access_review.roster import ROSTER_MAX_BYTES, IdpRoster, RosterTooLarge
from traceq.db import transaction
from traceq.db.ranges import BIGINT_MAX
from traceq.identity import Principal, reauthentication_required
from traceq.proposals.api import actor_of
from traceq.reports import (
    AccessReviewCounts,
    AccessReviewPrincipalEntry,
    AccessReviewRosterSummary,
    AccessReviewSodFinding,
    AccessReviewSystemActorEntry,
    ReportNotReproducible,
)

ExportId = Annotated[int, PathParam(ge=1, le=BIGINT_MAX)]
_MAX_REQUEST_BODY_BYTES = ROSTER_MAX_BYTES + 16_384


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AccessReviewPreviewRequest(_Model):
    from_at: datetime
    to_at: datetime
    review_note: Annotated[str | None, Field(max_length=2000)] = None
    idp_roster: IdpRoster | None = None


class IssueAccessReviewRequest(_Model):
    from_at: datetime
    to_at: datetime
    expected_content_hash: str
    review_note: Annotated[str | None, Field(max_length=2000)] = None
    idp_roster: IdpRoster | None = None


class AccessReviewPreviewResponse(_Model):
    from_at: datetime
    to_at: datetime
    review_note: str | None
    reconciliation_posture: str
    roster: AccessReviewRosterSummary | None
    counts: AccessReviewCounts
    principals: list[AccessReviewPrincipalEntry]
    sod_findings: list[AccessReviewSodFinding]
    system_actors: list[AccessReviewSystemActorEntry]
    content_hash: str


class AccessReviewExportView(_Model):
    id: int
    at: datetime
    subject: str
    issuer: str
    name: str
    from_at: datetime
    to_at: datetime
    review_note: str | None
    approval_note: str
    reconciliation_posture: str
    roster: AccessReviewRosterSummary | None
    counts: AccessReviewCounts
    snapshot_hash: str
    pdf_sha256: str
    template_version: str
    typst_version: str
    electronic_signature: audit.ElectronicSignatureView | None = None


class AccessReviewListResponse(_Model):
    items: list[AccessReviewExportView]
    has_more: bool
    next_before_id: int | None


class _BoundedJsonRoute(APIRoute):
    """Enforce the 512 KB roster payload cap while streaming request chunks."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original_route_handler = super().get_route_handler()

        async def custom_route_handler(request: Request) -> Response:
            if request.method == "POST":
                declared = request.headers.get("content-length")
                if (
                    declared is not None
                    and declared.isdigit()
                    and int(declared) > _MAX_REQUEST_BODY_BYTES
                ):
                    raise HTTPException(413, "request payload passes the 512 KB roster size cap")

                orig_receive = request.receive
                seen = 0

                async def bounded_receive() -> Message:
                    nonlocal seen
                    message = await orig_receive()
                    if message["type"] == "http.request":
                        body_chunk = message.get("body", b"")
                        seen += len(body_chunk)
                        if seen > _MAX_REQUEST_BODY_BYTES:
                            raise HTTPException(
                                413, "request payload passes the 512 KB roster size cap"
                            )
                    return message

                request = Request(request.scope, receive=bounded_receive)
            return await original_route_handler(request)

        return custom_route_handler


def _export_view(
    exp: engine.AccessReviewExport, sig: audit.ElectronicSignature | None
) -> AccessReviewExportView:
    return AccessReviewExportView(
        id=exp.id,
        at=exp.at,
        subject=exp.actor.subject,
        issuer=exp.actor.issuer,
        name=exp.actor.name,
        from_at=exp.from_at,
        to_at=exp.to_at,
        review_note=exp.review_note,
        approval_note=exp.approval_note,
        reconciliation_posture=exp.reconciliation_posture,
        roster=exp.roster,
        counts=exp.counts,
        snapshot_hash=exp.snapshot_hash,
        pdf_sha256=exp.pdf_sha256,
        template_version=exp.template_version,
        typst_version=exp.typst_version,
        electronic_signature=audit.signature_view(
            sig, verified=engine.signature_verified(exp, sig)
        ),
    )


def create_router(
    db: Engine | None,
    principal: Callable[..., Principal],
    *,
    fresh_auth: Callable[[Principal], Principal],
) -> APIRouter:
    """Create the authenticated Access Review HTTP router."""
    router = APIRouter(route_class=_BoundedJsonRoute)

    def database() -> Engine:
        if db is None:
            raise HTTPException(401, "authentication required")
        return db

    def _preview_response(p: engine.AccessReviewPreview) -> AccessReviewPreviewResponse:
        return AccessReviewPreviewResponse(
            from_at=p.from_at,
            to_at=p.to_at,
            review_note=p.review_note,
            reconciliation_posture=p.reconciliation_posture,
            roster=p.roster,
            counts=p.counts,
            principals=list(p.principals),
            sod_findings=list(p.sod_findings),
            system_actors=list(p.system_actors),
            content_hash=p.content_hash,
        )

    def _list_view(
        session: Session, exports: list[engine.AccessReviewExport], has_more: bool
    ) -> AccessReviewListResponse:
        sigs = audit.signatures_by_report_exports(session, [e.id for e in exports])
        items = [_export_view(e, sigs.get(e.id)) for e in exports]
        next_before_id = items[-1].id if has_more and items else None
        return AccessReviewListResponse(
            items=items,
            has_more=has_more,
            next_before_id=next_before_id,
        )

    @router.post(
        "/audit/access-reviews/preview",
        operation_id="previewAccessReview",
    )
    def preview_access_review_route(
        body: AccessReviewPreviewRequest,
        who: Annotated[Principal, Depends(principal)],
    ) -> AccessReviewPreviewResponse:
        """Preview a Periodic User-Access Review over [from_at, to_at]."""
        _ = who
        try:
            with transaction(database()) as session:
                preview = engine.preview_access_review(
                    session,
                    from_at=body.from_at,
                    to_at=body.to_at,
                    review_note=body.review_note,
                    idp_roster=body.idp_roster,
                )
        except RosterTooLarge as exc:
            raise HTTPException(413, str(exc)) from exc
        except engine.Refused as exc:
            raise HTTPException(422, str(exc)) from exc
        return _preview_response(preview)

    @router.post(
        "/audit/access-reviews",
        operation_id="issueAccessReview",
        status_code=201,
    )
    def issue_access_review_route(
        body: IssueAccessReviewRequest,
        who: Annotated[Principal, Depends(principal)],
    ) -> AccessReviewExportView:
        """Sign and export an immutable Periodic User-Access Review PDF snapshot."""
        if not who.may_approve:
            raise HTTPException(
                403,
                "signing an Access Review requires qualification-approver",
            )
        who = fresh_auth(who)
        try:
            with transaction(database()) as session:
                exp = engine.issue_access_review(
                    session,
                    actor_of(who),
                    from_at=body.from_at,
                    to_at=body.to_at,
                    expected_content_hash=body.expected_content_hash,
                    review_note=body.review_note,
                    idp_roster=body.idp_roster,
                    auth_time=who.auth_time,
                    jti=who.jti,
                    is_demo=who.is_demo,
                )
                sigs = audit.signatures_by_report_exports(session, [exp.id])
                return _export_view(exp, sigs.get(exp.id))
        except RosterTooLarge as exc:
            raise HTTPException(413, str(exc)) from exc
        except audit.SignatureAuthRequired as exc:
            raise reauthentication_required(str(exc)) from exc
        except (engine.Conflict, audit.SignatureReplayConflict) as exc:
            raise HTTPException(409, str(exc)) from exc
        except engine.Refused as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get(
        "/audit/access-reviews",
        operation_id="listAccessReviews",
    )
    def list_access_reviews_route(
        who: Annotated[Principal, Depends(principal)],
        limit: Annotated[int, Query(ge=1, le=200)] = 50,
        before_id: Annotated[int | None, Query(ge=1, le=BIGINT_MAX)] = None,
    ) -> AccessReviewListResponse:
        """List immutable Access Review exports, newest first."""
        _ = who
        with transaction(database()) as session:
            exports, has_more = engine.list_access_reviews(
                session,
                limit=limit,
                before_id=before_id,
            )
            return _list_view(session, exports, has_more)

    @router.get(
        "/audit/access-reviews/{export_id}/pdf",
        operation_id="downloadAccessReviewPdf",
        response_class=Response,
        responses={200: {"content": {"application/pdf": {}}}},
    )
    def download_access_review_pdf_route(
        export_id: ExportId,
        who: Annotated[Principal, Depends(principal)],
    ) -> Response:
        """Re-render and download a stored Access Review PDF (zero DB writes)."""
        _ = who
        try:
            with transaction(database()) as session:
                pdf_bytes = engine.render_stored_access_review_pdf(session, export_id)
        except engine.NotFound as exc:
            raise HTTPException(404, str(exc)) from exc
        except ReportNotReproducible as exc:
            raise HTTPException(409, str(exc)) from exc
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="access-review-{export_id}.pdf"'},
        )

    return router
