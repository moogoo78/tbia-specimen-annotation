"""Course assignments: the lock rules, completion, and bulk assignment.

A teacher (`users.is_teacher`, or an admin) runs a course; students join with
its invite code and are assigned records (`CourseTask`). An open task locks its
record against new values from anyone but the student, the course's teacher and
admins, until `locked_until`. Every write path that could put a value on a
record calls `check_unlocked` — this module is the one definition of the rule,
the way `workflow.py` is for status and licence.

**A lock ends by itself.** It is live only while its task is open *and*
`locked_until` is in the future, compared when read. Nothing runs to release
it, so a teacher who forgets cannot hold a record past the date. Completing,
returning, releasing or reassigning a task ends it at once; removing a member
or archiving a course returns their open tasks, which ends theirs.

**What a lock never blocks:** disagreeing, verifying, withdrawing and
relicensing. Those concern values already on the record, and only the
contributor may relicense, at any time, in any status — no lock overrides that.
Private drafts are allowed too; posting one is what the lock blocks.

**Time.** `models._now()` is aware UTC; SQLite hands `DateTime` back naive.
Comparisons happen in SQL, where SQLAlchemy writes both sides as the same UTC
string, and anything compared in Python goes through `utc()` first.
"""

from __future__ import annotations

import secrets
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import duck, source_tasks
from .models import Course, CourseMember, CourseTask, User

DEFAULT_LOCK = timedelta(days=14)
MAX_LOCK = timedelta(days=60)
MAX_GOAL = 200
COURSE_LOCK_CAP = 2000
CANDIDATE_CAP = 5000
# No 0/O/1/I/L: the code is read off a slide and typed by hand.
_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def now() -> datetime:
    return datetime.now(timezone.utc)


def utc(dt: datetime | None) -> datetime | None:
    """A datetime read back from SQLite (naive, but UTC) made comparable."""
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def new_invite_code(db: Session) -> str:
    while True:
        code = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(8))
        if db.scalar(select(Course.id).where(Course.invite_code == code)) is None:
            return code


def can_teach(user: User) -> bool:
    return bool(user.is_teacher) or user.role == "admin"


def is_course_owner(course: Course, user: User) -> bool:
    return user.role == "admin" or course.owner_id == user.id


def lock_end(course: Course, at: datetime | None = None, requested: datetime | None = None) -> datetime:
    """When a lock taken (or extended) at `at` ends: the requested date, else
    the course's due date, else 14 days on — never more than 60 days on, and
    never in the past."""
    at = at or now()
    end = utc(requested) or utc(course.due_at) or at + DEFAULT_LOCK
    end = min(end, at + MAX_LOCK)
    if end <= at:
        end = at + DEFAULT_LOCK
    return end


# ── The lock ───────────────────────────────────────────────────────────────

def live_lock(db: Session, occurrence_id: str) -> CourseTask | None:
    """The open task holding `occurrence_id` right now, if any."""
    return db.execute(
        select(CourseTask)
        .where(CourseTask.occurrence_id == occurrence_id,
               CourseTask.status == "open",
               CourseTask.locked_until > now())
        .order_by(CourseTask.id)
        .limit(1)
    ).scalar_one_or_none()


def may_write(db: Session, task: CourseTask | None, user: User | None) -> bool:
    """Whether `user` may put a value on a record whose live lock is `task`."""
    if task is None:
        return True
    if user is None:
        return False
    if user.role == "admin" or task.assignee_id == user.id:
        return True
    owner = db.scalar(select(Course.owner_id).where(Course.id == task.course_id))
    return owner == user.id


def _is_agreement(db: Session, kind: str, occurrence_id: str, row: Any) -> bool:
    """Whether `row` repeats a value already posted on its field — which is how
    Agree works here (it posts the same value under the agreer's name). That
    adds no new value to the record, so a lock does not block it."""
    from . import consensus

    model = consensus._model(kind)
    field = consensus.field_of(kind, row)
    key = consensus.value_key(kind, row)
    q = select(model).where(model.occurrence_id == occurrence_id, model.status == "posted")
    if kind == "annotation":
        q = q.where(model.field == field)
    return any(consensus.value_key(kind, r) == key for r in db.execute(q).scalars())


def check_unlocked(db: Session, occurrence_id: str, user: User,
                   kind: str | None = None, row: Any = None) -> None:
    """409 when the record is locked to someone else. Names nobody: the detail
    carries the end date only, and the record page shows the same. Pass the
    row being posted (`kind` + `row`) so agreeing with a value already on the
    record goes through."""
    task = live_lock(db, occurrence_id)
    if not may_write(db, task, user):
        if row is not None and kind and _is_agreement(db, kind, occurrence_id, row):
            return
        until = utc(task.locked_until).date().isoformat()
        raise HTTPException(
            status_code=409,
            detail=f"This record is assigned to a course until {until}",
        )


def lock_status(db: Session, occurrence_id: str, user: User | None) -> dict:
    task = live_lock(db, occurrence_id)
    return {
        "locked": task is not None,
        "until": utc(task.locked_until).isoformat() if task else None,
        "can_write": may_write(db, task, user),
    }


def complete_for(db: Session, occurrence_id: str, user: User, row: Any) -> None:
    """The student posted on a record they hold an open task for: complete it
    (ending the lock) and link the contribution to it. An expired open task
    completes too — the work was still done. Call only on a *posted* row."""
    task = db.execute(
        select(CourseTask)
        .where(CourseTask.occurrence_id == occurrence_id,
               CourseTask.assignee_id == user.id,
               CourseTask.status == "open")
        .order_by(CourseTask.id)
        .limit(1)
    ).scalar_one_or_none()
    if task is None:
        return
    task.status = "completed"
    task.completed_at = now()
    row.course_task_id = task.id


def return_open_tasks(db: Session, course_id: int, user_id: int | None = None) -> int:
    """Return every open task of a course (or of one member of it)."""
    q = select(CourseTask).where(CourseTask.course_id == course_id, CourseTask.status == "open")
    if user_id is not None:
        q = q.where(CourseTask.assignee_id == user_id)
    tasks = db.execute(q).scalars().all()
    for t in tasks:
        t.status = "returned"
    return len(tasks)


# ── Bulk assignment ────────────────────────────────────────────────────────

def _member_need(db: Session, course_id: int, members: list[CourseMember]) -> dict[int, int]:
    """Goal minus open and completed tasks, per member user id."""
    held = dict(db.execute(
        select(CourseTask.assignee_id, func.count())
        .where(CourseTask.course_id == course_id,
               CourseTask.status.in_(("open", "completed")))
        .group_by(CourseTask.assignee_id)
    ).all())
    return {m.user_id: max(0, m.goal - held.get(m.user_id, 0)) for m in members}


def _live_lock_count(db: Session, course_id: int) -> int:
    return db.scalar(
        select(func.count()).select_from(CourseTask)
        .where(CourseTask.course_id == course_id, CourseTask.status == "open",
               CourseTask.locked_until > now())
    ) or 0


def _taken_ids(db: Session, course_id: int, ids: list[str]) -> set[str]:
    """Of `ids`, those already in this course (any status) or open or
    completed in any course — the Python side of the exclusion."""
    if not ids:
        return set()
    rows = db.execute(
        select(CourseTask.occurrence_id)
        .where(CourseTask.occurrence_id.in_(ids),
               (CourseTask.course_id == course_id)
               | CourseTask.status.in_(("open", "completed")))
    ).scalars().all()
    return set(rows)


async def candidates(db: Session, course_id: int, where: str, params: list[Any], need: int) -> list[str]:
    """Up to `need` record ids matching the filter, gaps first, none of which a
    course has already taken.

    The exclusion has to happen *inside* the query: the completeness flags in
    DuckDB never change (enrichment lives in annotations), so the same filter
    returns the same gaps-first records every run, and a capped window filtered
    afterwards would fill with already-assigned ids and report a shortfall
    while the filter still matched millions. Over the ATTACH it is one
    `NOT EXISTS`; without it, page through and filter each page in SQLite.

    Excludes any record with a task in this course, and any record open or
    completed in any course — an expired open task is still on someone's
    list, so it is not dealt out twice. Also excludes records a local source's
    own volunteers have (`source_tasks`: PPI sheets with a NatureDB volunteer
    task), for the same reason, and inside the query for the same reason."""
    need = min(need, CANDIDATE_CAP)
    if need <= 0:
        return []
    held = source_tasks.held_ids()
    order = " ORDER BY completeness_score ASC, id ASC"
    if duck.annotations_attached():
        excl = (
            "NOT EXISTS (SELECT 1 FROM ann.course_tasks t WHERE t.occurrence_id = occurrence.id"
            " AND (t.course_id = ? OR t.status IN ('open', 'completed')))"
        )
        excl_params: list[Any] = [course_id]
        if held:
            # An anti-join DuckDB hashes, not list_contains, which scans the
            # ~10k-id list per row: 11.5s against 1.2s over the whole store.
            excl += " AND occurrence.id NOT IN (SELECT unnest(?::VARCHAR[]))"
            excl_params.append(sorted(held))
        clause = f"{where} AND {excl}" if where else f" WHERE {excl}"
        rows = await duck.query(
            f"SELECT id FROM occurrence{clause}{order} LIMIT ?", params + excl_params + [need]
        )
        return [r["id"] for r in rows]

    out: list[str] = []
    offset, page = 0, max(need, 500)
    while len(out) < need:
        rows = await duck.query(
            f"SELECT id FROM occurrence{where}{order} LIMIT ? OFFSET ?", params + [page, offset]
        )
        if not rows:
            break
        ids = [r["id"] for r in rows if r["id"] not in held]
        taken = _taken_ids(db, course_id, ids)
        out.extend(i for i in ids if i not in taken)
        offset += page
    return out[:need]


async def assign(db: Session, course: Course, teacher: User, members: list[CourseMember],
                 where: str, params: list[Any]) -> dict:
    """Top each member up to their goal from the filter, round-robin, in one
    transaction. Returns what each got and how many each is short."""
    need = _member_need(db, course.id, members)
    room = max(0, COURSE_LOCK_CAP - _live_lock_count(db, course.id))
    total = min(sum(need.values()), room)
    ids = await candidates(db, course.id, where, params, total)
    # The candidates were read through DuckDB, outside this session: drop any a
    # concurrent assign took since, so two runs cannot lock one record twice.
    taken = _taken_ids(db, course.id, ids)
    ids = [i for i in ids if i not in taken]

    at = now()
    until = lock_end(course, at)
    given = {uid: 0 for uid in need}
    pending = [uid for uid in need if need[uid] > 0]
    queue = deque(ids)
    while pending and queue:
        for uid in list(pending):
            if not queue:
                break
            db.add(CourseTask(course_id=course.id, occurrence_id=queue.popleft(),
                              assignee_id=uid, assigned_by_id=teacher.id, status="open",
                              assigned_at=at, locked_until=until))
            given[uid] += 1
            if given[uid] >= need[uid]:
                pending.remove(uid)
    db.commit()
    short = sum(need[uid] - given[uid] for uid in need)
    return {
        "assigned": sum(given.values()),
        "locked_until": until.isoformat(),
        "members": [
            {"user_id": uid, "given": given[uid], "short": need[uid] - given[uid]}
            for uid in need
        ],
        # Why a run came up short, when part of the reason is the source's own
        # volunteers: counted only on a shortfall, since it costs a scan.
        "skipped_source": await held_matching(where, params) if short else 0,
    }


async def held_matching(where: str, params: list[Any]) -> int:
    """How many records matching the filter a local source's volunteers have
    (`source_tasks`) — the ones `candidates` left out for that reason."""
    held = source_tasks.held_ids()
    if not held:
        return 0
    cond = "occurrence.id IN (SELECT unnest(?::VARCHAR[]))"
    clause = f"{where} AND {cond}" if where else f" WHERE {cond}"
    rows = await duck.query(f"SELECT count(*) AS n FROM occurrence{clause}", params + [sorted(held)])
    return int(rows[0]["n"]) if rows else 0
