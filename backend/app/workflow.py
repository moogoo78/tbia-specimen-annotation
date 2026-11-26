"""The contribution workflow rules, shared by every kind of contribution.

An annotation (one field) and an identification (one determination) are
different shapes of work under the *same* rules: who may create in which
status, who may edit, who may relicense, who may withdraw, who may verify. Two
routers enforce them, so each rule is defined once here.

**Nobody reviews a post.** It stands when it is made; a field's shown value is
the community's (app/consensus.py), and a curator — an institution account —
may verify one on their own institution's records. So:

- a posted value is **immutable**: others agree or disagree with *that* value,
  and changing it under them would change what they said. To change your mind,
  withdraw it and post again (iNaturalist's rule).
- a draft (annotations only) is its author's to edit until posted.
- no one edits anyone else's work, curators and admins included.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from .models import DEFAULT_LICENSE, LICENSES, User

CREATE_STATUSES = {"draft", "posted"}


def _check_license(license: str) -> str:
    if license not in LICENSES:
        raise HTTPException(
            status_code=400, detail=f"license must be one of {', '.join(LICENSES)}"
        )
    return license


def check_create_status(status: str) -> None:
    """A new contribution starts as a private draft or posted."""
    if status not in CREATE_STATUSES:
        raise HTTPException(status_code=400, detail="status must be draft or posted")


def resolve_license(requested: str | None, user: User) -> str:
    """An unstated licence is the contributor's own default, not a platform guess."""
    return _check_license(requested or user.default_license or DEFAULT_LICENSE)


def is_curator(user: User) -> bool:
    """Holds the curator role (or admin). *Which* records they may verify is
    `curation.can_verify` — the role alone is not the scope."""
    return user.role in ("curator", "admin")


def can_identify(user: User) -> bool:
    """Recording a determination takes the identifier flag (admins always may).
    Independent of the role: a contributor or a curator may hold it."""
    return bool(user.is_identifier) or user.role == "admin"


def check_content_edit(row: Any, user: User) -> None:
    """Only a draft is editable, and only by its author."""
    if row.contributor_id != user.id:
        raise HTTPException(status_code=403, detail="Not your contribution")
    if row.status != "draft":
        raise HTTPException(
            status_code=400,
            detail="A posted value cannot be edited; withdraw it and post again",
        )


def apply_license(row: Any, license: str, user: User) -> None:
    """Relicensing is the contributor's alone — at any time, in any status.

    Restating the terms someone else released their work under is never part of
    anyone else's job, so no role inherits it — not even an admin.

    There is no status past which it freezes, which is iNaturalist's rule and
    the right one: what cannot be revoked is the copy a provider already took,
    not the record. An export states the terms in force when it ran, that
    delivered file keeps them, and a later change applies to exports from here
    on. Freezing the row instead would confuse "you cannot take back what you
    gave" with "you may never change your mind", and only the first is true."""
    if row.contributor_id != user.id:
        raise HTTPException(status_code=403, detail="Only the contributor may set the licence")
    row.license = _check_license(license)


def apply_status(row: Any, status: str, user: User) -> None:
    """The author's two moves: post a draft, withdraw a post. One way only."""
    if row.contributor_id != user.id:
        raise HTTPException(status_code=403, detail="Not your contribution")
    if status == "posted":
        if row.status != "draft":
            raise HTTPException(status_code=400, detail="Only a draft can be posted")
    elif status == "withdrawn":
        if row.status != "posted":
            raise HTTPException(status_code=400, detail="Only a posted value can be withdrawn")
        # A withdrawn value is not the field's value any more, verified or not.
        row.verified_by = row.verified_at = None
    elif status == "draft":
        raise HTTPException(status_code=400, detail="Cannot revert to draft")
    else:
        raise HTTPException(status_code=400, detail=f"Unknown status {status}")
    row.status = status
