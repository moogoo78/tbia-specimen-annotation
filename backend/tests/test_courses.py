"""Courses and assignment locks (app/assignments.py, api/courses.py).

Every test builds its own course and tears it down — tasks, members, and any
contribution its users posted — so the session store other tests read is left
as it was found, and no lock outlives the test that took it."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from tests.conftest import auth_header

ADMIN = "admin@tbia.test"
IDENTIFIER = "contributor@tbia.test"  # holds the identifier flag
CURATOR = "curator@tbia.test"         # curator for TEST, the fixture's institution
TEACHER = "teacher@course.test"
STUDENT_A = "student-a@course.test"
STUDENT_B = "student-b@course.test"
STRANGER = "stranger@course.test"
COURSE_USERS = (TEACHER, STUDENT_A, STUDENT_B, STRANGER)
DS_A = {"tbia_dataset_id": "DS-A"}  # r1, r2, r5
FIELD = "locality"


@pytest.fixture(scope="module", autouse=True)
def course_users(client):
    from app.db import SessionLocal
    from app.models import User

    with SessionLocal() as db:
        for i, email in enumerate(COURSE_USERS):
            if db.execute(select(User).where(User.email == email)).scalar_one_or_none() is None:
                db.add(User(email=email, display_name=f"Course User {i}", role="contributor",
                            is_teacher=(email == TEACHER)))
        db.commit()
    yield


def _h(client, email):
    return auth_header(client, email)


def _uid(client, email):
    return client.get("/api/auth/me", headers=_h(client, email)).json()["id"]


@pytest.fixture
def course(client):
    """A course with both students joined at goal 1; removed afterwards with
    everything it and its users wrote."""
    from app import consensus
    from app.db import SessionLocal
    from app.models import Annotation, Course, CourseMember, CourseTask, Identification, User

    t0 = datetime.now(timezone.utc) - timedelta(seconds=1)
    res = client.post("/api/courses", headers=_h(client, TEACHER), json={"title": "Botany 101"})
    assert res.status_code == 200, res.text
    c = res.json()
    for s in (STUDENT_A, STUDENT_B):
        assert client.post("/api/courses/join", headers=_h(client, s),
                           json={"code": c["invite_code"]}).status_code == 200
        client.patch(f"/api/courses/{c['id']}/members/{_uid(client, s)}",
                     headers=_h(client, TEACHER), json={"goal": 1})
    yield c

    with SessionLocal() as db:
        uids = list(db.execute(select(User.id).where(
            User.email.in_(COURSE_USERS + (IDENTIFIER, ADMIN)))).scalars())
        touched = set()
        for model, kind in ((Annotation, "annotation"), (Identification, "identification")):
            rows = db.execute(select(model).where(
                model.contributor_id.in_(uids), model.created >= t0)).scalars().all()
            for r in rows:
                touched.add((kind, r.occurrence_id, consensus.field_of(kind, r)))
                db.delete(r)
        db.flush()
        for kind, occ, field in touched:
            consensus.recompute(db, kind, occ, field)
        db.query(CourseTask).filter(CourseTask.course_id == c["id"]).delete()
        db.query(CourseMember).filter(CourseMember.course_id == c["id"]).delete()
        db.query(Course).filter(Course.id == c["id"]).delete()
        db.commit()


def _assign(client, course_id, params=None, body=None):
    return client.post(f"/api/courses/{course_id}/assign", headers=_h(client, TEACHER),
                       params=params or DS_A, json=body)


def _task_of(client, email):
    items = client.get("/api/me/tasks", headers=_h(client, email)).json()["items"]
    return [t for t in items if t["status"] == "open"]


def _post(client, email, occ, status="posted", value="Somewhere"):
    return client.post(f"/api/occurrences/{occ}/annotations", headers=_h(client, email),
                       json={"field": FIELD, "proposed_value": value, "status": status})


# ── the teacher flag and joining ───────────────────────────────────────────

def test_only_teachers_create_courses(client):
    res = client.post("/api/courses", headers=_h(client, STRANGER), json={"title": "x"})
    assert res.status_code == 403
    assert client.get("/api/auth/me", headers=_h(client, TEACHER)).json()["is_teacher"] is True


def test_admin_grants_the_teacher_flag(client):
    adm, sid = _h(client, ADMIN), _uid(client, STRANGER)
    try:
        res = client.patch(f"/api/admin/users/{sid}", headers=adm, json={"is_teacher": True})
        assert res.status_code == 200 and res.json()["is_teacher"] is True
        assert res.json()["role"] == "contributor"  # a flag beside the role
    finally:
        client.patch(f"/api/admin/users/{sid}", headers=adm, json={"is_teacher": False})
    assert client.post("/api/courses", headers=_h(client, STRANGER),
                       json={"title": "x"}).status_code == 403


def test_join_is_idempotent_and_regenerating_kills_the_old_code(client, course):
    h = _h(client, STUDENT_A)
    assert client.post("/api/courses/join", headers=h, json={"code": course["invite_code"]}).status_code == 200
    detail = client.get(f"/api/courses/{course['id']}", headers=_h(client, TEACHER)).json()
    assert len(detail["members"]) == 2

    new = client.post(f"/api/courses/{course['id']}/invite-code", headers=_h(client, TEACHER)).json()
    assert new["invite_code"] != course["invite_code"]
    res = client.post("/api/courses/join", headers=_h(client, STRANGER), json={"code": course["invite_code"]})
    assert res.status_code == 404


def test_who_may_read_a_course(client, course):
    assert client.get(f"/api/courses/{course['id']}", headers=_h(client, STRANGER)).status_code == 403
    mine = client.get(f"/api/courses/{course['id']}", headers=_h(client, STUDENT_A)).json()
    assert "members" not in mine and "invite_code" not in mine["course"]
    teacher = client.get(f"/api/courses/{course['id']}", headers=_h(client, TEACHER)).json()
    # The teacher sees names whether or not the student opted in to being named.
    assert all(m["name"].startswith("Course User") for m in teacher["members"])


def test_goal_cap(client, course):
    res = client.patch(f"/api/courses/{course['id']}/members/{_uid(client, STUDENT_A)}",
                       headers=_h(client, TEACHER), json={"goal": 500})
    assert res.status_code == 400


# ── assignment ─────────────────────────────────────────────────────────────

def test_assign_tops_up_gaps_first_and_never_twice(client, course):
    res = _assign(client, course["id"])
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["assigned"] == 2
    a, b = _task_of(client, STUDENT_A), _task_of(client, STUDENT_B)
    assert len(a) == 1 and len(b) == 1 and a[0]["occurrence_id"] != b[0]["occurrence_id"]
    # Gaps first: r2 (score 0) goes before the fuller r5 and r1.
    assert {a[0]["occurrence_id"], b[0]["occurrence_id"]} == {"r2", "r5"}

    again = _assign(client, course["id"]).json()
    assert again["assigned"] == 0  # both at goal


def test_rerun_after_completion_skips_completed_records(client, course):
    _assign(client, course["id"])
    done = _task_of(client, STUDENT_A)[0]["occurrence_id"]
    assert _post(client, STUDENT_A, done).status_code == 200
    client.patch(f"/api/courses/{course['id']}/members/{_uid(client, STUDENT_A)}",
                 headers=_h(client, TEACHER), json={"goal": 2})
    out = _assign(client, course["id"]).json()
    assert out["assigned"] == 1
    new = [t["occurrence_id"] for t in _task_of(client, STUDENT_A)]
    assert new and done not in new
    # r1 is the only DS-A record nobody has been given.
    assert new == ["r1"]


def test_shortfall_is_reported(client, course):
    for s in (STUDENT_A, STUDENT_B):
        client.patch(f"/api/courses/{course['id']}/members/{_uid(client, s)}",
                     headers=_h(client, TEACHER), json={"goal": 3})
    out = _assign(client, course["id"]).json()
    assert out["assigned"] == 3  # DS-A has three records
    assert sum(m["short"] for m in out["members"]) == 3


def test_course_lock_cap(client, course, monkeypatch):
    from app import assignments

    monkeypatch.setattr(assignments, "COURSE_LOCK_CAP", 1)
    out = _assign(client, course["id"]).json()
    assert out["assigned"] == 1


def test_assign_without_the_attach(client, course, monkeypatch):
    from app import duck

    _assign(client, course["id"], body={"member_ids": [_uid(client, STUDENT_A)]})
    first = _task_of(client, STUDENT_A)[0]["occurrence_id"]
    monkeypatch.setattr(duck, "annotations_attached", lambda: False)
    out = _assign(client, course["id"]).json()
    assert out["assigned"] == 1
    assert _task_of(client, STUDENT_B)[0]["occurrence_id"] != first



@pytest.mark.parametrize("attached", [True, False])
def test_assign_skips_records_a_local_source_is_working_on(client, course, monkeypatch, attached):
    """A PPI sheet with a NatureDB volunteer task is not dealt out here."""
    from app import duck, source_tasks

    monkeypatch.setattr(source_tasks, "held_ids", lambda: frozenset({"r2"}))
    if not attached:
        monkeypatch.setattr(duck, "annotations_attached", lambda: False)
    out = _assign(client, course["id"]).json()
    given = {t["occurrence_id"] for e in (STUDENT_A, STUDENT_B) for t in _task_of(client, e)}
    assert out["assigned"] == 2
    assert "r2" not in given  # the gappiest record, so it would otherwise go first
    assert given == {"r5", "r1"}


def test_a_shortfall_says_how_many_the_source_holds(client, course, monkeypatch):
    from app import source_tasks

    monkeypatch.setattr(source_tasks, "held_ids", lambda: frozenset({"r2", "elsewhere"}))
    for s in (STUDENT_A, STUDENT_B):
        client.patch(f"/api/courses/{course['id']}/members/{_uid(client, s)}",
                     headers=_h(client, TEACHER), json={"goal": 3})
    out = _assign(client, course["id"]).json()
    assert out["assigned"] == 2  # r1 and r5: DS-A's three, less the held r2
    assert out["skipped_source"] == 1  # only r2 is in the filter


def test_no_shortfall_no_skipped_count(client, course, monkeypatch):
    from app import source_tasks

    monkeypatch.setattr(source_tasks, "held_ids", lambda: frozenset({"r2"}))
    assert _assign(client, course["id"]).json()["skipped_source"] == 0


def test_held_ids_reads_the_registry_named_file_and_follows_changes(tmp_path, monkeypatch):
    import json
    import os

    from app import source_tasks

    tasks = tmp_path / "ppi-volunteer-tasks.json"
    registry = tmp_path / "registry.json"
    registry.write_text(json.dumps({"institutions": {"X": {"datasets": {"naturedb-ppi-5": {
        "local": {"id_prefix": "ppi-", "tasks_file": str(tasks)}}}}}}))
    monkeypatch.setattr(source_tasks, "REGISTRY_PATH", str(registry))
    monkeypatch.setattr(source_tasks, "_cache", None)

    assert source_tasks.held_ids() == frozenset()  # no file yet: nothing held

    tasks.write_text(json.dumps({"tasks": [
        {"unit_id": 1, "status": "completed"},
        {"unit_id": 2, "status": "assigned"},
        {"unit_id": 3, "status": "cancelled"},  # not a held status
    ]}))
    assert source_tasks.held_ids() == frozenset({"ppi-1", "ppi-2"})

    tasks.write_text(json.dumps({"tasks": [{"unit_id": 4, "status": "assigned"}]}))
    st = tasks.stat()
    os.utime(tasks, (st.st_atime, st.st_mtime + 5))  # a refresh is a newer file
    assert source_tasks.held_ids() == frozenset({"ppi-4"})

    tasks.write_text("not json")
    os.utime(tasks, (st.st_atime, st.st_mtime + 10))
    assert source_tasks.held_ids() == frozenset()  # unreadable: assign as before

# ── the lock ───────────────────────────────────────────────────────────────

def _locked_record(client, course):
    _assign(client, course["id"], body={"member_ids": [_uid(client, STUDENT_A)]})
    return _task_of(client, STUDENT_A)[0]


def test_stranger_is_refused_and_named_nobody(client, course):
    occ = _locked_record(client, course)["occurrence_id"]
    res = _post(client, STRANGER, occ)
    assert res.status_code == 409
    assert "until" in res.json()["detail"] and "Course User" not in res.json()["detail"]
    assert client.post(f"/api/occurrences/{occ}/transcribe-request",
                       headers=_h(client, STRANGER)).status_code == 409
    # transcribe-now: open the route to everyone, so the lock is what refuses.
    adm = _h(client, ADMIN)
    client.put("/api/transcribe/config", json={"route": "now"}, headers=adm)
    try:
        assert client.post(f"/api/occurrences/{occ}/transcribe-now",
                           headers=_h(client, STRANGER)).status_code == 409
    finally:
        client.put("/api/transcribe/config", json={"route": "queue"}, headers=adm)


def test_identification_is_refused_too(client, course):
    occ = _locked_record(client, course)["occurrence_id"]
    res = client.post(f"/api/occurrences/{occ}/identifications", headers=_h(client, IDENTIFIER),
                      json={"scientific_name": "Chilodontia laevis",
                            "name_according_to": "Flora of Taiwan"})
    assert res.status_code == 409


def test_draft_allowed_but_not_posted_during_the_lock(client, course):
    occ = _locked_record(client, course)["occurrence_id"]
    draft = _post(client, STRANGER, occ, status="draft")
    assert draft.status_code == 200
    res = client.patch(f"/api/annotations/{draft.json()['id']}", headers=_h(client, STRANGER),
                       json={"status": "posted"})
    assert res.status_code == 409
    assert client.get("/api/annotations?mine=true", headers=_h(client, STRANGER)).status_code == 200


def test_teacher_and_admin_pass_the_lock(client, course):
    occ = _locked_record(client, course)["occurrence_id"]
    assert _post(client, TEACHER, occ, value="Teacher").status_code == 200
    assert _post(client, ADMIN, occ, value="Admin").status_code == 200
    # Neither completed the student's task.
    assert _task_of(client, STUDENT_A)


def test_assignee_posting_completes_the_task_and_ends_the_lock(client, course):
    task = _locked_record(client, course)
    occ = task["occurrence_id"]
    draft = _post(client, STUDENT_A, occ, status="draft")
    assert draft.status_code == 200 and _task_of(client, STUDENT_A)  # a draft completes nothing
    res = client.patch(f"/api/annotations/{draft.json()['id']}", headers=_h(client, STUDENT_A),
                       json={"status": "posted"})
    assert res.status_code == 200
    assert not _task_of(client, STUDENT_A)
    done = client.get("/api/me/tasks", headers=_h(client, STUDENT_A)).json()["items"]
    assert done[0]["state"] == "completed"
    assert _post(client, STRANGER, occ).status_code == 200

    from app.db import SessionLocal
    from app.models import Annotation
    with SessionLocal() as db:
        assert db.get(Annotation, draft.json()["id"]).course_task_id == task["id"]


def test_what_a_lock_never_blocks(client, course):
    # A value already on r2 before the lock, by the stranger.
    before = _post(client, STRANGER, "r2", value="Before")
    assert before.status_code == 200
    ann = before.json()["id"]
    _assign(client, course["id"], body={"member_ids": [_uid(client, STUDENT_A)]})
    assert _task_of(client, STUDENT_A)[0]["occurrence_id"] == "r2"

    h = _h(client, IDENTIFIER)
    assert client.post(f"/api/annotations/{ann}/disagree", headers=h, json={}).status_code == 200
    assert client.delete(f"/api/annotations/{ann}/disagree", headers=h).status_code == 200
    assert client.post(f"/api/annotations/{ann}/verify", headers=_h(client, CURATOR)).status_code == 200
    assert client.delete(f"/api/annotations/{ann}/verify", headers=_h(client, CURATOR)).status_code == 200
    s = _h(client, STRANGER)
    assert client.patch(f"/api/annotations/{ann}", headers=s, json={"license": "CC0-1.0"}).status_code == 200
    assert client.patch(f"/api/annotations/{ann}", headers=s, json={"status": "withdrawn"}).status_code == 200
    assert client.post("/api/occurrences/r2/extract", headers=s).status_code == 200


def test_an_expired_lock_blocks_nobody(client, course):
    from app.db import SessionLocal
    from app.models import CourseTask

    task = _locked_record(client, course)
    with SessionLocal() as db:
        t = db.get(CourseTask, task["id"])
        t.locked_until = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    assert _post(client, STRANGER, task["occurrence_id"]).status_code == 200
    items = client.get("/api/me/tasks", headers=_h(client, STUDENT_A)).json()["items"]
    assert items[0]["state"] == "expired"


def test_lock_endpoint(client, course):
    occ = _locked_record(client, course)["occurrence_id"]
    anon = client.get(f"/api/occurrences/{occ}/lock")
    assert anon.status_code == 200
    assert anon.json()["locked"] is True and anon.json()["can_write"] is False
    assert "no-store" in anon.headers["cache-control"]
    assert set(anon.json()) == {"locked", "until", "can_write"}
    mine = client.get(f"/api/occurrences/{occ}/lock", headers=_h(client, STUDENT_A)).json()
    assert mine["can_write"] is True
    assert client.get("/api/occurrences/r3/lock").json() == {"locked": False, "until": None, "can_write": True}


# ── ending a lock early ────────────────────────────────────────────────────

def test_reassign_moves_the_lock(client, course):
    task = _locked_record(client, course)
    res = client.patch(f"/api/tasks/{task['id']}", headers=_h(client, TEACHER),
                       json={"assignee_id": _uid(client, STUDENT_B)})
    assert res.status_code == 200
    occ = task["occurrence_id"]
    assert _post(client, STUDENT_A, occ).status_code == 409
    assert _post(client, STUDENT_B, occ).status_code == 200


def test_extend_is_capped(client, course):
    task = _locked_record(client, course)
    far = (datetime.now(timezone.utc) + timedelta(days=365)).isoformat()
    res = client.patch(f"/api/tasks/{task['id']}", headers=_h(client, TEACHER), json={"locked_until": far})
    until = datetime.fromisoformat(res.json()["locked_until"])
    assert until <= datetime.now(timezone.utc) + timedelta(days=60, minutes=1)


def test_release_return_remove_and_archive_end_locks(client, course):
    tid = _locked_record(client, course)["id"]
    assert client.patch(f"/api/tasks/{tid}", headers=_h(client, TEACHER), json={"release": True}).json()["state"] == "returned"

    task = _locked_record(client, course)
    assert client.post(f"/api/tasks/{task['id']}/return", headers=_h(client, STRANGER)).status_code == 403
    assert client.post(f"/api/tasks/{task['id']}/return", headers=_h(client, STUDENT_A)).status_code == 200
    assert not _task_of(client, STUDENT_A)

    task = _locked_record(client, course)
    res = client.delete(f"/api/courses/{course['id']}/members/{_uid(client, STUDENT_A)}",
                        headers=_h(client, TEACHER))
    assert res.json()["returned"] == 1
    assert client.get(f"/api/occurrences/{task['occurrence_id']}/lock").json()["locked"] is False

    # DS-A is used up in this course (a record is dealt once per course): use DS-B.
    _assign(client, course["id"], params={"tbia_dataset_id": "DS-B"})
    occ = _task_of(client, STUDENT_B)[0]["occurrence_id"]
    client.patch(f"/api/courses/{course['id']}", headers=_h(client, TEACHER), json={"archived": True})
    assert client.get(f"/api/occurrences/{occ}/lock").json()["locked"] is False


def test_utc_normalises_naive_datetimes():
    from app.assignments import utc

    naive = datetime(2026, 1, 1, 12, 0)
    assert utc(naive).tzinfo is timezone.utc
    assert utc(naive) < datetime(2026, 1, 1, 13, 0, tzinfo=timezone.utc)


def test_agreeing_passes_the_lock_but_a_new_value_does_not(client, course):
    # A value already on r2 before the lock.
    assert _post(client, IDENTIFIER, "r2", value="Yangmingshan").status_code == 200
    _assign(client, course["id"], body={"member_ids": [_uid(client, STUDENT_A)]})
    assert _task_of(client, STUDENT_A)[0]["occurrence_id"] == "r2"
    # Agree = the same value again (normalised as consensus.value_key does).
    assert _post(client, STRANGER, "r2", value="  yangmingshan ").status_code == 200
    assert _post(client, STRANGER, "r2", value="Somewhere else").status_code == 409


def test_agreeing_with_an_identification_passes_the_lock(client, course):
    from app.db import SessionLocal
    from app.models import User

    ident = {"scientific_name": "Chilodontia laevis", "name_according_to": "Flora of Taiwan"}
    assert client.post("/api/occurrences/r2/identifications", headers=_h(client, IDENTIFIER),
                       json=ident).status_code == 200
    _assign(client, course["id"], body={"member_ids": [_uid(client, STUDENT_A)]})
    with SessionLocal() as db:
        db.query(User).filter(User.email == STRANGER).update({"is_identifier": True})
        db.commit()
    try:
        s = _h(client, STRANGER)
        assert client.post("/api/occurrences/r2/identifications", headers=s, json=ident).status_code == 200
        other = {**ident, "scientific_name": "Chilodontia other"}
        assert client.post("/api/occurrences/r2/identifications", headers=s, json=other).status_code == 409
    finally:
        with SessionLocal() as db:
            db.query(User).filter(User.email == STRANGER).update({"is_identifier": False})
            db.commit()
