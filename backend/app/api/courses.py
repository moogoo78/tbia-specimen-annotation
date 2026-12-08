"""Courses: a teacher assigns students records with goals (app/assignments.py).

Every route here is per-user and stays at `cache.py`'s `private, no-store`
default — including `GET /api/occurrences/{id}/lock`, which is why lock state
is not part of the edge-cached record payload.

**Names.** The teacher's view of a course shows each member's name and ORCID
iD whether or not they opted in to being named (`users.show_in_ranking`). That
is a deliberate exception to `models.public_name()`, like the provider export:
only the course's teacher and admins see it, and joining with the invite code
is the student's consent — the join screen says so. Nothing public here names
a student; the lock endpoint names nobody at all.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import assignments, auth, search
from ..assignments import MAX_GOAL, now, utc
from ..contributions_store import attach_records
from ..db import get_session
from ..models import Course, CourseMember, CourseTask, User
from .occurrences import filters_dep

router = APIRouter(prefix="/api", tags=["courses"])


class CourseCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    due_at: datetime | None = None


class CoursePatch(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    due_at: datetime | None = None
    clear_due: bool = False
    archived: bool | None = None


class JoinBody(BaseModel):
    code: str


class GoalBody(BaseModel):
    goal: int = Field(ge=0)


class AssignBody(BaseModel):
    # Default: every member.
    member_ids: list[int] | None = None


class TaskPatch(BaseModel):
    assignee_id: int | None = None
    locked_until: datetime | None = None
    release: bool = False


# ── helpers ────────────────────────────────────────────────────────────────

def _course(db: Session, course_id: int) -> Course:
    c = db.get(Course, course_id)
    if c is None:
        raise HTTPException(status_code=404, detail="Course not found")
    return c


def _owned(db: Session, course_id: int, user: User) -> Course:
    c = _course(db, course_id)
    if not assignments.is_course_owner(c, user):
        raise HTTPException(status_code=403, detail="Not your course")
    return c


def _iso(dt: datetime | None) -> str | None:
    return utc(dt).isoformat() if dt else None


def _state(t: CourseTask, at: datetime) -> str:
    """open | expired | completed | returned — expired is derived, never stored."""
    if t.status == "open" and utc(t.locked_until) <= at:
        return "expired"
    return t.status


def _course_out(c: Course, owner: bool) -> dict:
    out = {"id": c.id, "title": c.title, "due_at": _iso(c.due_at),
           "archived": bool(c.archived), "created": _iso(c.created), "owner_id": c.owner_id}
    if owner:
        out["invite_code"] = c.invite_code
    return out


async def _tasks_out(db: Session, tasks: list[CourseTask]) -> list[dict]:
    at = now()
    titles = dict(db.execute(
        select(Course.id, Course.title).where(Course.id.in_({t.course_id for t in tasks}))
    ).all()) if tasks else {}
    rows = [{
        "id": t.id, "course_id": t.course_id, "course_title": titles.get(t.course_id),
        "occurrence_id": t.occurrence_id, "assignee_id": t.assignee_id,
        "status": t.status, "state": _state(t, at),
        "assigned_at": _iso(t.assigned_at), "locked_until": _iso(t.locked_until),
        "completed_at": _iso(t.completed_at),
    } for t in tasks]
    await attach_records(rows)
    return rows


def _progress(db: Session, course_id: int, user_ids: list[int] | None = None) -> dict[int, dict]:
    at = now()
    q = select(CourseTask).where(CourseTask.course_id == course_id)
    if user_ids is not None:
        q = q.where(CourseTask.assignee_id.in_(user_ids))
    out: dict[int, dict] = {}
    for t in db.execute(q).scalars():
        p = out.setdefault(t.assignee_id, {"open": 0, "expired": 0, "completed": 0, "returned": 0})
        p[_state(t, at)] += 1
    return out


# ── courses ────────────────────────────────────────────────────────────────

@router.post("/courses")
def create_course(body: CourseCreate, user: User = Depends(auth.current_user),
                  db: Session = Depends(get_session)):
    if not assignments.can_teach(user):
        raise HTTPException(status_code=403, detail="Teacher status required")
    c = Course(title=body.title.strip(), owner_id=user.id, due_at=utc(body.due_at),
               invite_code=assignments.new_invite_code(db))
    db.add(c)
    db.commit()
    db.refresh(c)
    return _course_out(c, owner=True)


@router.get("/courses")
def list_courses(user: User = Depends(auth.current_user), db: Session = Depends(get_session)):
    owned = db.execute(select(Course).where(Course.owner_id == user.id)
                       .order_by(Course.created.desc())).scalars().all()
    joined = db.execute(
        select(Course, CourseMember.goal).join(CourseMember, CourseMember.course_id == Course.id)
        .where(CourseMember.user_id == user.id).order_by(Course.created.desc())
    ).all()
    counts = dict(db.execute(
        select(CourseMember.course_id, func.count()).where(
            CourseMember.course_id.in_([c.id for c in owned])).group_by(CourseMember.course_id)
    ).all()) if owned else {}
    return {
        "can_teach": assignments.can_teach(user),
        "owned": [{**_course_out(c, owner=True), "n_members": counts.get(c.id, 0)} for c in owned],
        "joined": [{**_course_out(c, owner=False), "goal": goal,
                    "progress": _progress(db, c.id, [user.id]).get(user.id)}
                   for c, goal in joined],
    }


@router.get("/courses/{course_id}")
async def get_course(course_id: int, user: User = Depends(auth.current_user),
                     db: Session = Depends(get_session)):
    c = _course(db, course_id)
    owner = assignments.is_course_owner(c, user)
    member = db.execute(select(CourseMember).where(
        CourseMember.course_id == c.id, CourseMember.user_id == user.id)).scalar_one_or_none()
    if not owner and member is None:
        raise HTTPException(status_code=403, detail="Not a member of this course")

    if not owner:
        tasks = db.execute(select(CourseTask).where(
            CourseTask.course_id == c.id, CourseTask.assignee_id == user.id)
            .order_by(CourseTask.id)).scalars().all()
        return {"course": _course_out(c, owner=False), "goal": member.goal,
                "progress": _progress(db, c.id, [user.id]).get(user.id),
                "tasks": await _tasks_out(db, tasks)}

    rows = db.execute(
        select(CourseMember, User).join(User, User.id == CourseMember.user_id)
        .where(CourseMember.course_id == c.id).order_by(func.lower(User.display_name))
    ).all()
    progress = _progress(db, c.id)
    tasks = db.execute(select(CourseTask).where(CourseTask.course_id == c.id)
                       .order_by(CourseTask.assignee_id, CourseTask.id)).scalars().all()
    return {
        "course": _course_out(c, owner=True),
        # Names regardless of show_in_ranking: see the module docstring.
        "members": [{
            "user_id": u.id, "name": u.public_display_name or u.display_name, "orcid": u.orcid,
            "goal": m.goal, "joined_at": _iso(m.joined_at),
            "progress": progress.get(u.id, {"open": 0, "expired": 0, "completed": 0, "returned": 0}),
        } for m, u in rows],
        "tasks": await _tasks_out(db, tasks),
    }


@router.patch("/courses/{course_id}")
def update_course(course_id: int, body: CoursePatch, user: User = Depends(auth.current_user),
                  db: Session = Depends(get_session)):
    c = _owned(db, course_id, user)
    if body.title is not None:
        c.title = body.title.strip()
    if body.clear_due:
        c.due_at = None
    elif body.due_at is not None:
        c.due_at = utc(body.due_at)
    if body.archived is not None:
        if body.archived and not c.archived:
            assignments.return_open_tasks(db, c.id)  # ends every lock it holds
        c.archived = body.archived
    db.commit()
    db.refresh(c)
    return _course_out(c, owner=True)


@router.post("/courses/{course_id}/invite-code")
def regenerate_code(course_id: int, user: User = Depends(auth.current_user),
                    db: Session = Depends(get_session)):
    c = _owned(db, course_id, user)
    c.invite_code = assignments.new_invite_code(db)
    db.commit()
    return _course_out(c, owner=True)


@router.post("/courses/join")
def join_course(body: JoinBody, user: User = Depends(auth.current_user),
                db: Session = Depends(get_session)):
    code = body.code.strip().upper()
    c = db.execute(select(Course).where(Course.invite_code == code)).scalar_one_or_none()
    if c is None or c.archived:
        raise HTTPException(status_code=404, detail="No open course has that code")
    exists = db.execute(select(CourseMember).where(
        CourseMember.course_id == c.id, CourseMember.user_id == user.id)).scalar_one_or_none()
    if exists is None:
        db.add(CourseMember(course_id=c.id, user_id=user.id, goal=0))
        db.commit()
    return _course_out(c, owner=assignments.is_course_owner(c, user))


@router.patch("/courses/{course_id}/members/{user_id}")
def set_goal(course_id: int, user_id: int, body: GoalBody,
             user: User = Depends(auth.current_user), db: Session = Depends(get_session)):
    c = _owned(db, course_id, user)
    if body.goal > MAX_GOAL:
        raise HTTPException(status_code=400, detail=f"A goal is at most {MAX_GOAL} records")
    m = db.execute(select(CourseMember).where(
        CourseMember.course_id == c.id, CourseMember.user_id == user_id)).scalar_one_or_none()
    if m is None:
        raise HTTPException(status_code=404, detail="Not a member of this course")
    m.goal = body.goal
    db.commit()
    return {"user_id": user_id, "goal": m.goal}


@router.delete("/courses/{course_id}/members/{user_id}")
def remove_member(course_id: int, user_id: int, user: User = Depends(auth.current_user),
                  db: Session = Depends(get_session)):
    c = _owned(db, course_id, user)
    m = db.execute(select(CourseMember).where(
        CourseMember.course_id == c.id, CourseMember.user_id == user_id)).scalar_one_or_none()
    if m is None:
        raise HTTPException(status_code=404, detail="Not a member of this course")
    returned = assignments.return_open_tasks(db, c.id, user_id)
    db.delete(m)
    db.commit()
    return {"removed": user_id, "returned": returned}


@router.post("/courses/{course_id}/assign")
async def assign(course_id: int, body: AssignBody | None = None,
                 f: search.Filters = Depends(filters_dep),
                 user: User = Depends(auth.current_user), db: Session = Depends(get_session)):
    """Top members up to their goals from the occurrence search's own filters —
    Explore's query string, unchanged."""
    c = _owned(db, course_id, user)
    if c.archived:
        raise HTTPException(status_code=400, detail="This course is archived")
    q = select(CourseMember).where(CourseMember.course_id == c.id)
    if body and body.member_ids is not None:
        q = q.where(CourseMember.user_id.in_(body.member_ids))
    members = db.execute(q.order_by(CourseMember.id)).scalars().all()
    where, params = search.build_where(f)
    return await assignments.assign(db, c, user, members, where, params)


# ── tasks ──────────────────────────────────────────────────────────────────

@router.get("/me/tasks")
async def my_tasks(user: User = Depends(auth.current_user), db: Session = Depends(get_session)):
    tasks = db.execute(select(CourseTask).where(CourseTask.assignee_id == user.id)
                       .order_by(CourseTask.locked_until, CourseTask.id)).scalars().all()
    return {"items": await _tasks_out(db, tasks)}


def _task(db: Session, task_id: int) -> CourseTask:
    t = db.get(CourseTask, task_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return t


@router.post("/tasks/{task_id}/return")
async def return_task(task_id: int, user: User = Depends(auth.current_user),
                      db: Session = Depends(get_session)):
    t = _task(db, task_id)
    c = _course(db, t.course_id)
    if t.assignee_id != user.id and not assignments.is_course_owner(c, user):
        raise HTTPException(status_code=403, detail="Not your task")
    if t.status != "open":
        raise HTTPException(status_code=400, detail="Only an open task can be given back")
    t.status = "returned"
    db.commit()
    return (await _tasks_out(db, [t]))[0]


@router.patch("/tasks/{task_id}")
async def update_task(task_id: int, body: TaskPatch, user: User = Depends(auth.current_user),
                      db: Session = Depends(get_session)):
    """Teacher: reassign (a new lock for the new student), extend, or release."""
    t = _task(db, task_id)
    c = _owned(db, t.course_id, user)
    if t.status != "open":
        raise HTTPException(status_code=400, detail="Only an open task can be changed")
    at = now()
    if body.release:
        t.status = "returned"
    else:
        if body.assignee_id is not None and body.assignee_id != t.assignee_id:
            member = db.execute(select(CourseMember).where(
                CourseMember.course_id == c.id,
                CourseMember.user_id == body.assignee_id)).scalar_one_or_none()
            if member is None:
                raise HTTPException(status_code=400, detail="Not a member of this course")
            t.assignee_id = body.assignee_id
            t.assigned_at = at
            t.locked_until = assignments.lock_end(c, at)
        if body.locked_until is not None:
            t.locked_until = assignments.lock_end(c, at, body.locked_until)
    db.commit()
    return (await _tasks_out(db, [t]))[0]


@router.get("/occurrences/{occ_id}/lock")
def occurrence_lock(occ_id: str, user: User | None = Depends(auth.optional_user),
                    db: Session = Depends(get_session)):
    """`{locked, until, can_write}` — names nobody. Never publicly cached."""
    return assignments.lock_status(db, occ_id, user)
