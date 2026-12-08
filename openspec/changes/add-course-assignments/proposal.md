## Why

A teacher who wants a class of college students to transcribe specimen labels has no way to
do it here today. Every contributor works alone: they find a record in Explore, fill a gap,
and leave. There is no way to hand a student a set of records, give them a goal, see how far
they have got, or stop two students — or a student and a stranger — from transcribing the
same sheet at the same time.

NatureDB already solved the first half of this with `VolunteerTask` (one row per assigned
specimen, bulk assignment, auto-complete on save, a completed/assigned progress figure), and
its volunteers know that workflow. This change brings the same shape to ISLAND, adapted to
two things NatureDB does not have: anyone signed in may annotate any record (the community
model in `app/consensus.py`), and assignments must not hold records forever when a teacher
forgets to release them.

## What Changes

- **A teacher flag**, `users.is_teacher`, set by an admin on `/admin/users` beside
  `is_identifier`. A flag, not a fourth role: a contributor or a curator may also teach.
- **Courses.** A teacher creates a course (title, due date) and gets an invite code.
  Students sign in with ORCID and join with the code; joining is their consent to the
  teacher seeing their progress under their name. The teacher sets a **goal per student**
  (a number of records).
- **Bulk assignment from Explore.** A teacher filters Explore as usual and assigns the
  result to the course: each selected student is topped up to their goal from the filtered
  records, gaps first. Explore's query string is the API's query string, so the server
  re-runs exactly the filter on screen and snapshots the record ids.
- **An assignment locks its record for a bounded time.** While a task is open and its
  `locked_until` is in the future, only the assigned student (and the course's teacher, and
  admins) may put a new value on that record. The lock ends by itself at `locked_until` —
  no job has to release it, so a forgotten lock cannot outlive its date — and ends at once
  when the student completes or returns the task.
- **Auto-complete.** A task completes when its student posts an annotation or an
  identification on the record — NatureDB's complete-on-save.
- **My tasks** on `/me`: the student's open tasks, each with its lock date, their progress
  against their goal, and a way to give a task back.
- **A minimal teacher view** per course: members, goals, completed / assigned / open, lock
  dates, reassigning a task, extending or releasing its lock, removing a member.
- **The record page says a record is locked** ("Assigned to a course until 2026-12-22")
  without naming the student, and disables the form for everyone the lock excludes.

### Phase 2 (not in this change)

- Quality figures on the teacher view (posts that became the shown value, posts disagreed
  with), from `consensus.py`.
- CSV export of a course's progress for grading.
- Reminders before a lock expires.

### Non-goals

- **No access restriction beyond the lock.** Unlike NatureDB, an assignment does not limit
  what a student may open or annotate, and an expired or completed assignment restricts
  nobody. A course is a to-do list with a time-boxed claim, not a permission system.
- **No new authority over data.** A teacher cannot verify, relicense, or edit a student's
  contribution, and the community model decides the shown value exactly as before.
- **No change to how contributors are named in public.** Students stay under
  `models.public_name()` on every public surface.
- **No "next job" queue.** Records are assigned up front, the way NatureDB does it.

## Capabilities

### New Capabilities

- `course-assignments`: teachers run courses whose students are assigned occurrence records
  with per-student goals; an open assignment holds a time-limited lock on its record against
  new values from anyone else.

### Modified Capabilities

<!-- None of the existing specs (`occurrence-store-build`, `tbia-export-inspect`,
     `sampling-event-reference`, `species-browse`) changes. The annotation and
     identification write paths gain a lock check, specified under `course-assignments`. -->

## Impact

- **Backend**: new `app/assignments.py` (lock policy, completion), new `app/api/courses.py`
  (courses, members, assignment, tasks, lock status) registered in `main.py`'s router
  tuple; lock checks added to the write endpoints in `api/annotations.py` and
  `api/identifications.py`; `api/users.py` accepts `is_teacher`.
- **Data**: three new tables in `annotations.sqlite` (`courses`, `course_members`,
  `course_tasks`) via `create_all`; `users.is_teacher` and a nullable `course_task_id` on
  `annotations` and `identifications` via `db._add_columns()`. All user work, all in the
  irreplaceable store; no ForeignKey into `reference.sqlite`. No DuckDB change.
- **Frontend**: `/courses`, `/courses/:id`, `/join/:code`; a "My tasks" panel on `/me`; an
  "Assign to course" action on Explore for teachers; a lock banner on the record page; the
  teacher toggle on `/admin/users`; i18n keys in `en` and `zh`.
- **Caching**: every new endpoint stays at the `cache.py` default (`private, no-store`).
  Lock state is deliberately not added to the edge-cached `GET /api/occurrences/{id}`.
