"""Public volunteer ranking — who has closed the most metadata gaps.

The only annotation-side endpoint that does *not* require a session: the point
is to recognise contributors publicly. Names are opt-in
(``users.show_in_ranking``, applied through ``models.public_name`` — the same
call every other named surface makes); everyone else is returned without a name
and shown as "Contributor #<id>", so the board can be public without publishing
anyone's identity by default.

Aggregated in one GROUP BY over SQLite — never by counting rows client-side the
way the dashboard does.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from fastapi import Depends

from ..contributions_store import COUNTED, count_columns
from ..db import get_session
from ..models import Annotation, User, public_name

router = APIRouter(prefix="/api", tags=["volunteers"])


def _month_start() -> datetime:
    now = datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


@router.get("/volunteers")
def volunteers(
    range: str = Query(default="all", pattern="^(all|month)$"),
    limit: int = Query(default=20, le=100),
    db: Session = Depends(get_session),
):
    """Contributors ranked by work the records now show.

    Ranked on posts carrying their field's shown value (verified or community,
    `consensus.py`), with all posts and distinct records reported alongside — a
    volunteer who fills eight fields on one specimen and one who improves eight
    specimens both show their real shape.
    """
    # The same three columns a contributor's own profile selects
    # (contributions_store.count_columns), so a board row and the page it opens
    # cannot print different numbers for the same person.
    n_posted, n_current, n_records = count_columns()

    stmt = (
        select(User.id, User.display_name, User.public_display_name, User.show_in_ranking,
               n_posted, n_current, n_records)
        .join(Annotation, Annotation.contributor_id == User.id)
        # Drafts are private and withdrawn values taken back — never counted.
        .where(Annotation.status == COUNTED)
        .group_by(User.id)
        # Ties fall through records then posts, then id, so the order is
        # stable across requests rather than whatever SQLite happens to return.
        .order_by(n_current.desc(), n_records.desc(), n_posted.desc(), User.id)
        .limit(limit)
    )
    if range == "month":
        stmt = stmt.where(Annotation.created >= _month_start())

    rows = db.execute(stmt).all()
    return {
        "range": range,
        "items": [
            {
                "rank": i,
                "user_id": r.id,
                # Withheld unless the volunteer opted in — the display name must
                # not leave the server for anyone who hasn't.
                "name": public_name(r),
                "anonymous": not r.show_in_ranking,
                "n_posted": r.n_posted,
                "n_current": r.n_current,
                "n_records": r.n_records,
            }
            for i, r in enumerate(rows, 1)
        ],
    }
