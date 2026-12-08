from fastapi import APIRouter, Body, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import assignments, auth, consensus, curation, duck, extract, notify, pipeline, policy, search, workflow
from ..annotations_store import _serialize
from ..config import settings
from ..contributions_store import attach_records, status_counts
from ..db import get_session
from ..models import (
    Annotation,
    TranscribeRequest,
    User,
    public_name,
)
from ..schemas import (
    AnnotationCreate,
    AnnotationUpdate,
    DisagreeBody,
    ExtractPaste,
    ExtractPromptResponse,
    ExtractResponse,
    TranscribeConfig,
    TranscribeConfigUpdate,
    TranscribeOptions,
    TranscribeRequestOut,
)

router = APIRouter(prefix="/api", tags=["annotations"])

def _out(db: Session, a: Annotation) -> dict:
    named = consensus.disagreements_for(db, "annotation", [a.id])
    return _serialize(a, public_name(db.get(User, a.contributor_id)), named.get(a.id, []))


def _get(db: Session, ann_id: int) -> Annotation:
    ann = db.get(Annotation, ann_id)
    if ann is None:
        raise HTTPException(status_code=404, detail="Annotation not found")
    return ann


@router.post("/occurrences/{occ_id}/extract", response_model=ExtractResponse)
async def ai_extract(occ_id: str, user: User = Depends(auth.current_user)):
    record = await search.get_detail(occ_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Occurrence not found")
    return extract.extract(record)


@router.get("/occurrences/{occ_id}/extract-prompt", response_model=ExtractPromptResponse)
async def ai_extract_prompt(occ_id: str, user: User = Depends(auth.current_user)):
    """Build a ready-to-paste prompt (+ image URL) for the user's own AI chat."""
    record = await search.get_detail(occ_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Occurrence not found")
    return extract.build_prompt(record)


@router.post("/occurrences/{occ_id}/extract-paste", response_model=ExtractResponse)
async def ai_extract_paste(
    occ_id: str, body: ExtractPaste, user: User = Depends(auth.current_user)
):
    """Parse the JSON the user pastes back into AI-draft fields."""
    try:
        return extract.parse_pasted(occ_id, body.raw)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/transcribe/config", response_model=TranscribeConfig)
async def transcribe_config(db: Session = Depends(get_session)):
    """The models the "auto" preset resolves to, plus the route in force. Mirrors
    the fallback logic in pipeline.transcribe_record: single mode uses
    anthropic_model and no OCR pass; two_stage uses ocr_model -> field_model.

    The route comes from the admin-set policy, not from who is asking — every
    caller is told the same thing, because it is what *their* click will do."""
    route = policy.transcribe_route(db)
    if settings.transcribe_mode == "single":
        return TranscribeConfig(
            mode="single", ocr_model=None, field_model=settings.anthropic_model, route=route,
        )
    return TranscribeConfig(
        mode="two_stage", ocr_model=settings.ocr_model, field_model=settings.field_model,
        route=route,
    )


@router.put("/transcribe/config", response_model=TranscribeConfig)
async def set_transcribe_config(
    body: TranscribeConfigUpdate,
    user: User = Depends(auth.require_role("admin")),
    db: Session = Depends(get_session),
):
    """Set the system-wide transcribe route. Admin-only, and it moves what every
    contributor's click does — under "now" their request pays for the vision call
    and holds the connection while it runs — so it is one deliberate act by one
    role, rather than a per-record choice each caller makes for themselves."""
    try:
        policy.set_transcribe_route(db, body.route, user.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return await transcribe_config(db)


@router.post("/occurrences/{occ_id}/transcribe-request", response_model=TranscribeRequestOut)
async def schedule_transcribe(
    occ_id: str,
    opts: TranscribeOptions | None = Body(default=None),
    user: User = Depends(auth.current_user),
    db: Session = Depends(get_session),
):
    """Schedule a record for transcription: persist the request (occurrence id +
    who scheduled it + optional pipeline overrides) and ping Discord. The Discord
    ping is best-effort and never blocks the request.

    The worker later stores what it read on this same row (`result_json`); the
    record page turns that into prefilled form values for whoever asked. Nothing
    here or there writes an annotation — a person does, by submitting."""
    record = await duck.query_one("SELECT id FROM occurrence WHERE id = ?", [occ_id])
    if record is None:
        raise HTTPException(status_code=404, detail="Occurrence not found")
    # Queues vision cost for a record someone else is reading.
    assignments.check_unlocked(db, occ_id, user)

    opts = opts or TranscribeOptions()
    if opts.mode is not None and opts.mode not in ("single", "two_stage"):
        raise HTTPException(status_code=400, detail="mode must be 'single' or 'two_stage'")

    req = TranscribeRequest(
        occurrence_id=occ_id, contributor_id=user.id,
        mode=opts.mode, ocr_model=opts.ocr_model, field_model=opts.field_model,
    )
    db.add(req)
    db.commit()
    db.refresh(req)

    notified = notify.transcribe_scheduled(occ_id, user.id)
    out = TranscribeRequestOut.model_validate(req)
    out.notified = notified
    return out


@router.post("/occurrences/{occ_id}/transcribe-now", response_model=TranscribeRequestOut)
async def transcribe_now(
    occ_id: str,
    opts: TranscribeOptions | None = Body(default=None),
    user: User = Depends(auth.current_user),
    db: Session = Depends(get_session),
):
    """Transcribe a record **now**, in this request, instead of queueing it.

    Same destination as the queue: one `transcribe_requests` row carrying the
    transcription in `result_json`, so a record looks the same afterwards
    whichever route produced it. What differs is who waits and who pays — the
    caller holds the connection for the tens of seconds a vision call takes, and
    the call is billed the moment they click.

    Neither route contributes anything. The proposal reaches the person who
    asked for it as prefilled values in the record's annotation form, and their
    submit is what writes annotations.

    **Who may call it is policy, not role alone.** An admin always may. Everyone
    else may exactly when an admin has switched the system-wide route to "now"
    (`policy.transcribe_route`) — the same value the UI reads to decide which
    button to show. The check is here rather than only in the UI because the
    endpoint is reachable without it, and "the switch is set to queue" has to
    mean nobody is spending vision calls inline, not just that nobody is being
    offered the option.

    No Discord ping either: that notification exists to tell a human the worker
    has something to drain, and here it has already been drained.

    A failure (no API key, unreadable image, model error) is *not* a 500 —
    `process_one` records it on the row, and the response carries
    `status="failed"` with the reason in `error`, exactly as the worker would.
    """
    if user.role != "admin" and policy.transcribe_route(db) != "now":
        raise HTTPException(status_code=403, detail="Run-now is disabled; use the queue")

    record = await duck.query_one("SELECT id FROM occurrence WHERE id = ?", [occ_id])
    if record is None:
        raise HTTPException(status_code=404, detail="Occurrence not found")
    # Queues vision cost for a record someone else is reading.
    assignments.check_unlocked(db, occ_id, user)

    opts = opts or TranscribeOptions()
    if opts.mode is not None and opts.mode not in ("single", "two_stage"):
        raise HTTPException(status_code=400, detail="mode must be 'single' or 'two_stage'")

    # A record already waiting in the queue is *run*, not queued a second time:
    # the worker drains by status, so a fresh row would leave the pending one to
    # be transcribed again later and write a duplicate set of drafts. Running the
    # existing row also keeps the drafts credited to whoever asked for them — the
    # admin supplied the impatience, not the request.
    req = db.execute(
        select(TranscribeRequest)
        .where(TranscribeRequest.occurrence_id == occ_id)
        .where(TranscribeRequest.status == "pending")
        .order_by(TranscribeRequest.created.desc())
    ).scalars().first()

    if req is None:
        req = TranscribeRequest(
            occurrence_id=occ_id, contributor_id=user.id,
            mode=opts.mode, ocr_model=opts.ocr_model, field_model=opts.field_model,
        )
        db.add(req)
        db.commit()
        db.refresh(req)

    n = await pipeline.process_one(db, req)
    db.refresh(req)

    out = TranscribeRequestOut.model_validate(req)
    out.n_fields = n
    return out


@router.post("/occurrences/{occ_id}/annotations")
async def create_annotation(
    occ_id: str,
    body: AnnotationCreate,
    user: User = Depends(auth.current_user),
    db: Session = Depends(get_session),
):
    record = await duck.query_one(
        "SELECT dataset_name FROM occurrence WHERE id = ?", [occ_id]
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Occurrence not found")
    workflow.check_create_status(body.status)
    license = workflow.resolve_license(body.license, user)

    ann = Annotation(
        occurrence_id=occ_id,
        dataset_name=record["dataset_name"],
        field=body.field,
        original_value=body.original_value,
        proposed_value=body.proposed_value,
        source=body.source,
        ai_value=body.ai_value,
        ai_confidence=body.ai_confidence,
        ai_model=body.ai_model,
        ai_raw=body.ai_raw,
        note=body.note,
        status=body.status,
        license=license,
        contributor_id=user.id,
    )
    if ann.status == "posted":
        # A private draft collides with nobody; posting is what a lock blocks
        # (agreeing — the same value again — excepted).
        assignments.check_unlocked(db, occ_id, user, "annotation", ann)
    db.add(ann)
    if ann.status == "posted":
        assignments.complete_for(db, occ_id, user, ann)
        consensus.recompute_row(db, "annotation", ann)
    db.commit()
    db.refresh(ann)
    return _out(db, ann)


@router.patch("/annotations/{ann_id}")
def update_annotation(
    ann_id: int,
    body: AnnotationUpdate,
    user: User = Depends(auth.current_user),
    db: Session = Depends(get_session),
):
    ann = _get(db, ann_id)

    # The rules (who may edit, relicense, post, withdraw) are workflow.py's,
    # shared with identifications so the two kinds cannot drift apart.
    if body.proposed_value is not None or body.note is not None:
        workflow.check_content_edit(ann, user)
        if body.proposed_value is not None:
            ann.proposed_value = body.proposed_value
        if body.note is not None:
            ann.note = body.note
    if body.license is not None:
        workflow.apply_license(ann, body.license, user)
    if body.status is not None:
        posting = body.status == "posted"
        if posting and ann.contributor_id == user.id and ann.status == "draft":
            # A draft saved before a lock must not post during it.
            assignments.check_unlocked(db, ann.occurrence_id, user, "annotation", ann)
        workflow.apply_status(ann, body.status, user)
        if posting:
            assignments.complete_for(db, ann.occurrence_id, user, ann)
        consensus.recompute_row(db, "annotation", ann)

    db.commit()
    db.refresh(ann)
    return _out(db, ann)


@router.post("/annotations/{ann_id}/disagree")
def disagree_annotation(
    ann_id: int,
    body: DisagreeBody | None = None,
    user: User = Depends(auth.current_user),
    db: Session = Depends(get_session),
):
    ann = _get(db, ann_id)
    consensus.disagree(db, "annotation", ann, user, body.comment if body else None)
    db.commit()
    db.refresh(ann)
    return _out(db, ann)


@router.delete("/annotations/{ann_id}/disagree")
def undisagree_annotation(
    ann_id: int,
    user: User = Depends(auth.current_user),
    db: Session = Depends(get_session),
):
    ann = _get(db, ann_id)
    consensus.undisagree(db, "annotation", ann, user)
    db.commit()
    db.refresh(ann)
    return _out(db, ann)


@router.post("/annotations/{ann_id}/verify")
async def verify_annotation(
    ann_id: int,
    user: User = Depends(auth.current_user),
    db: Session = Depends(get_session),
):
    ann = _get(db, ann_id)
    await curation.require_verify(user, ann.occurrence_id)
    consensus.verify(db, "annotation", ann, user)
    db.commit()
    db.refresh(ann)
    return _out(db, ann)


@router.delete("/annotations/{ann_id}/verify")
async def unverify_annotation(
    ann_id: int,
    user: User = Depends(auth.current_user),
    db: Session = Depends(get_session),
):
    ann = _get(db, ann_id)
    await curation.require_verify(user, ann.occurrence_id)
    consensus.unverify(db, "annotation", ann)
    db.commit()
    db.refresh(ann)
    return _out(db, ann)


@router.get("/annotations")
async def list_annotations(
    status: str | None = None,
    dataset_name: str | None = None,
    mine: bool = False,
    occurrence_id: str | None = None,
    limit: int = Query(default=100, le=500),
    offset: int = 0,
    user: User = Depends(auth.current_user),
    db: Session = Depends(get_session),
):
    # Everything except the status filter. The per-status summary is built over
    # this, so narrowing the list to one status leaves the breakdown whole --
    # otherwise picking "posted" would report that nothing else exists.
    base = []
    if dataset_name:
        base.append(Annotation.dataset_name == dataset_name)
    if occurrence_id:
        base.append(Annotation.occurrence_id == occurrence_id)
    if mine:
        base.append(Annotation.contributor_id == user.id)
    conds = base + ([Annotation.status == status] if status else [])

    total = db.scalar(select(func.count()).select_from(Annotation).where(*conds))
    rows = db.execute(
        select(Annotation).where(*conds)
        .order_by(Annotation.modified.desc()).limit(limit).offset(offset)
    ).scalars().all()
    items = [_out(db, a) for a in rows]
    # The specimen each annotation improved, so a caller can group by it. Same
    # lookup the contributor pages use — "an annotation with its record" has one
    # definition, and the dashboard's list stops being a column of field names
    # with no way to tell which specimen any of them belongs to.
    await attach_records(items)
    # Counted in SQL over every matching row, not by filtering `items`: the
    # dashboard's tiles are a claim about all of the work, and `items` is one
    # page of it.
    return {"total": total, "items": items, "limit": limit, "offset": offset,
            "summary": status_counts(db, base)}
