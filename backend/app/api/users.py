"""Admin: every user, what they have contributed, their role and institution,
and the identifier flag.

Backs the /admin/users page. The writes here are the ones only an admin makes:
the role, the institution a curator speaks for (a registry code, checked
against the registry), and the identifier flag. Anything a user controls about
themselves stays on /me. An admin cannot change their own role, so the last
admin cannot lock everyone out by accident.

Drafts stay private even from an admin: they are counted, never listed. A
draft is working state its author has not offered to anyone, and "an admin can
read it" would make the /me promise conditional.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from .. import auth, curation
from ..db import get_session
from ..identifications_store import serialize as serialize_ident
from ..models import ROLES, Annotation, Identification, User, public_name

router = APIRouter(prefix="/api/admin/users", tags=["admin"])

SORTS = ("name", "created", "last_login", "annotations", "identifications")


class AdminUser(BaseModel):
    id: int
    orcid: str | None = None
    email: str | None = None
    display_name: str
    public_display_name: str | None = None
    show_in_ranking: bool = False
    role: str
    institution_code: str | None = None
    is_identifier: bool = False
    is_teacher: bool = False
    created: datetime | None = None
    last_login_at: datetime | None = None
    # Posted rows; "current" is those carrying their field's shown value.
    n_annotations: int = 0
    n_annotations_current: int = 0
    n_identifications: int = 0
    n_identifications_current: int = 0


class AdminUserPatch(BaseModel):
    """Every field optional: send only what changes. `institution_code` ""
    clears it."""
    is_identifier: bool | None = None
    is_teacher: bool | None = None
    role: str | None = None
    institution_code: str | None = None


def _counts(model):
    """Per-contributor (posted, current) counts as a subquery."""
    return (
        select(
            model.contributor_id.label("uid"),
            func.count().label("n"),
            func.sum(case((model.is_current.is_(True), 1), else_=0)).label("ok"),
        )
        .where(model.status == "posted")
        .group_by(model.contributor_id)
        .subquery()
    )


def _row(u: User, na=0, naok=0, ni=0, niok=0) -> AdminUser:
    return AdminUser(
        id=u.id, orcid=u.orcid, email=u.email, display_name=u.display_name,
        public_display_name=u.public_display_name, show_in_ranking=bool(u.show_in_ranking),
        role=u.role, institution_code=u.institution_code,
        is_identifier=bool(u.is_identifier), is_teacher=bool(u.is_teacher), created=u.created,
        last_login_at=u.last_login_at, n_annotations=na or 0, n_annotations_current=naok or 0,
        n_identifications=ni or 0, n_identifications_current=niok or 0,
    )


@router.get("")
def list_users(
    q: str | None = None,
    identifiers: bool = False,
    teachers: bool = False,
    role: str | None = None,
    sort: str = Query(default="name", pattern=f"^-?({'|'.join(SORTS)})$"),
    limit: int = Query(default=50, le=200),
    offset: int = 0,
    _: User = Depends(auth.require_role("admin")),
    db: Session = Depends(get_session),
):
    """`sort` is one of SORTS; a leading `-` reverses it. Counts default to
    descending order and names/dates to the natural one, so `annotations`
    lists the most active first."""
    a, i = _counts(Annotation), _counts(Identification)
    conds = []
    if q and q.strip():
        like = f"%{q.strip()}%"
        conds.append(or_(User.display_name.ilike(like), User.public_display_name.ilike(like),
                         User.orcid.ilike(like), User.email.ilike(like)))
    if identifiers:
        conds.append(User.is_identifier.is_(True))
    if teachers:
        conds.append(User.is_teacher.is_(True))
    if role:
        conds.append(User.role == role)

    desc = sort.startswith("-")
    key = sort.lstrip("-")
    col, natural_desc = {
        "name": (func.lower(User.display_name), False),
        "created": (User.created, True),
        "last_login": (User.last_login_at, True),
        "annotations": (func.coalesce(a.c.n, 0), True),
        "identifications": (func.coalesce(i.c.n, 0), True),
    }[key]
    order = col.desc() if natural_desc != desc else col.asc()
    if key == "last_login":
        order = order.nulls_last()

    base = (select(User, a.c.n, a.c.ok, i.c.n, i.c.ok)
            .outerjoin(a, a.c.uid == User.id).outerjoin(i, i.c.uid == User.id)
            .where(*conds))
    total = db.scalar(select(func.count()).select_from(User).where(*conds))
    rows = db.execute(base.order_by(order, User.id).limit(limit).offset(offset)).all()
    return {"total": total, "items": [_row(*r) for r in rows], "limit": limit, "offset": offset}


def _by_status(db: Session, model, uid: int) -> dict[str, int]:
    rows = db.execute(
        select(model.status, func.count()).where(model.contributor_id == uid).group_by(model.status)
    ).all()
    return {s: n for s, n in rows}


@router.get("/{user_id}")
def get_user(
    user_id: int,
    _: User = Depends(auth.require_role("admin")),
    db: Session = Depends(get_session),
):
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="User not found")
    ann, ident = _by_status(db, Annotation, u.id), _by_status(db, Identification, u.id)

    def current(model) -> int:
        return db.scalar(select(func.count()).select_from(model).where(
            model.contributor_id == u.id, model.status == "posted", model.is_current.is_(True))) or 0

    recent = db.execute(
        select(Identification)
        .where(Identification.contributor_id == u.id, Identification.status != "draft")
        .order_by(Identification.modified.desc(), Identification.id.desc()).limit(20)
    ).scalars().all()
    name = public_name(u)
    return {
        "user": _row(u, ann.get("posted", 0), current(Annotation),
                     ident.get("posted", 0), current(Identification)),
        "annotations_by_status": ann,
        "identifications_by_status": ident,
        "recent_identifications": [serialize_ident(r, name) for r in recent],
    }


@router.patch("/{user_id}")
async def update_user(
    user_id: int,
    body: AdminUserPatch,
    admin: User = Depends(auth.require_role("admin")),
    db: Session = Depends(get_session),
):
    """Set the role, the institution, the identifier flag.

    Withdrawing the flag stops new determinations only; what the person already
    identified stays theirs — the flag gates the act, it does not retract the
    work. Demoting a curator likewise leaves their verifications standing: they
    were true statements when made, and another curator can re-verify."""
    u = db.get(User, user_id)
    if u is None:
        raise HTTPException(status_code=404, detail="User not found")
    if body.role is not None and body.role != u.role:
        if body.role not in ROLES:
            raise HTTPException(status_code=400, detail=f"role must be one of {', '.join(ROLES)}")
        if u.id == admin.id:
            raise HTTPException(status_code=400, detail="You cannot change your own role")
        u.role = body.role
    if body.institution_code is not None:
        code = body.institution_code.strip() or None
        if code:
            from .occurrences import load_registry

            src = curation.find_source(await load_registry(), code)
            if src is None:
                raise HTTPException(status_code=400, detail=f"Unknown institution {code!r}")
            code = src["code"]
        u.institution_code = code
    if body.is_identifier is not None:
        u.is_identifier = body.is_identifier
    if body.is_teacher is not None:
        # Withdrawing it stops new courses; existing ones keep running.
        u.is_teacher = body.is_teacher
    db.commit()
    db.refresh(u)
    return _row(u)
