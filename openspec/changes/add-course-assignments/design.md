## Context

ISLAND's contributors work alone and anyone signed in may annotate any record. Each field's
shown value is decided by `app/consensus.py`; an institution's curator may verify one. Users
are keyed on their ORCID iD and created at first sign-in, so nobody can be enrolled before
they have signed in. Permissions beside the role are flags set by an admin (`is_identifier`),
and write rules live in one policy module each (`workflow.py`, `curation.py`, `policy.py`).

NatureDB's `VolunteerTask` (`app/models/collection.py` in that repo) is the model being
adapted: one row per assigned unit (`unit_id` unique), `assigned_by`, a status of
`assigned | completed`, auto-complete when the volunteer saves the unit, and progress as
completed over assigned. Assignments there are made by an admin script, never expire, and
restrict what a volunteer may open.

## Goals / Non-Goals

**Goals**

- A teacher can give each student in a course a set of records and a goal, from an Explore
  filter, without an admin or a script.
- Two people never transcribe one assigned record at the same time.
- A lock always ends by a known date, whether or not anybody remembers it.
- The student and the teacher can both see progress against the goal.

**Non-Goals**

- Restricting what anyone may open, or what a student may annotate outside the course.
- Any authority for a teacher over the data or over a student's contributions.
- Quality figures and grading export (phase 2).

## Decisions

### "Course", not "class"

`class` is a Darwin Core column in the occurrence store, already quoted in SQL and accessed
by bracket in TypeScript. A `class` table, route or type beside it would be a permanent
source of confusion. The UI may still say 班級 / "class" in Chinese and English labels.

### The teacher flag is a flag, not a role

Same reasoning as `is_identifier`: teaching is a permission to organise work, independent of
whether the person is a contributor or a curator, and an admin grants it on `/admin/users`.
Admins may always act as a teacher.

### Three tables in `annotations.sqlite`

```
courses         id, title, owner_id → users, invite_code (unique), due_at,
                archived, created
course_members  id, course_id → courses, user_id → users, goal, joined_at
                unique (course_id, user_id)
course_tasks    id, course_id → courses, occurrence_id (DuckDB id, not an FK),
                assignee_id → users, assigned_by_id → users, status,
                assigned_at, locked_until, completed_at
                index (occurrence_id, locked_until), index (assignee_id, status)
```

`status` is `open | completed | returned`. An open task whose `locked_until` has passed is
**expired** — derived at read time, never stored, so nothing has to run for it to become
true. It stays on the student's list (they may still do it), it simply no longer locks.

All three are user work and live in the irreplaceable store; `create_all` makes them at
startup. `users.is_teacher` and a nullable `course_task_id` on `annotations` and
`identifications` go through `db._add_columns()`, since `create_all` does not add columns to
existing tables.

### NatureDB's unique `unit_id` becomes "at most one live lock per record"

A unique `occurrence_id` would make a record assignable once, ever — a second course next
year could never use it. The rule instead: at most one task per occurrence that is `open`
and has `locked_until > now`. A partial index cannot express a condition on the current
time, so assignment checks it. The candidates are read through DuckDB, outside the write
session, so `assign` re-checks them against SQLite just before inserting and drops any a
concurrent run took in between. That leaves only the instant between that re-check and the
commit, which a classroom tool can accept.

**Expired open tasks still hold their records back from new assignments.** An expired task
no longer locks anything — anyone may post on the record — but it is still on its student's
list, so dealing the record to another course would put it on two lists at once. An
abandoned course therefore keeps its unfinished records out of other courses' assignments
until it is archived, which returns its open tasks.

### A lock is a fixed date, not a renewed lease

`locked_until` is set at assignment: the course's `due_at`, or 14 days from now if the
course has none, and never more than 60 days from now. The teacher may extend (within the
same cap) or release it. A fixed date is what the student and the teacher can both see and
plan around; an activity-renewed lease would hold a record as long as someone kept opening
it, which is the forgotten-lock problem again.

The lock ends:
- at `locked_until`, by the comparison alone;
- at once when the task completes, is returned by the student, or is released or
  reassigned by the teacher (reassigning starts a new lock for the new assignee);
- for every task of a member removed from the course, and every task of an archived course.

### One policy module: `app/assignments.py`

`check_unlocked(db, occurrence_id, user)` raises 409 when a live lock exists and the user is
not its assignee, the course's teacher or an admin. Every guarded endpoint calls it, the way
the license and status rules all go through `workflow.py`. The 409 detail carries the lock's
end date and nothing about who holds it.

**Time**: `models._now()` is timezone-aware UTC, while SQLite `DateTime` columns read back
naive. The check is done in SQL (`locked_until > :now`), where both sides are stored as UTC
strings; any Python-side comparison normalises to aware UTC first. A test pins both
directions, because a mismatch either raises or silently never locks.

### What a lock blocks, and what it never blocks

Blocked for anyone the lock excludes — every way a new value reaches the record (a
posted value is immutable, `workflow.check_content_edit`, so editing one is not a way):

| Endpoint | Why |
|---|---|
| `POST /occurrences/{id}/annotations` with `status=posted` | a new value |
| `PATCH /annotations/{id}` draft → posted | otherwise a draft saved before the lock posts during it |
| `POST /occurrences/{id}/identifications` | a new determination |
| `POST /occurrences/{id}/transcribe-request`, `transcribe-now` | queues AI cost for a record someone else is reading |

Never blocked: **agreeing** (posting the same value someone already posted on that field,
which is how Agree works here: it adds no new value), disagree and its undo, verify and unverify, withdraw, and relicensing.
Agreeing or disagreeing concerns values already on the record, which the student is not
writing; a curator's verification is the institution's statement and outranks a course;
withdrawing takes a value away rather than adding one; and *only the contributor may
relicense, at any time, in any status* (root `CLAUDE.md`), which a lock must not override.

Private drafts by others stay allowed: drafts appear nowhere but `/me`, so they cannot
collide with the student's work, and posting one is what the lock blocks.

`extract` and `extract-paste` return a proposal and write nothing, so they are not guarded.

### Completion is the student's posted contribution

When the assignee posts an annotation or identification on an occurrence where they hold an
open task (create with `status=posted`, or draft → posted), the same transaction marks the
task `completed`, stamps `completed_at`, and sets the row's `course_task_id`. This is
NatureDB's auto-complete-on-save, moved to the point where a contribution becomes public.
`course_task_id` is what lets progress count work done *for the course*, rather than anything
the student ever did on those records. It is set server-side only, never from the request.

### Bulk assignment re-runs the Explore query

`POST /api/courses/{id}/assign` takes Explore's filters through the existing `filters_dep`,
because Explore's query string *is* the API's (frontend `CLAUDE.md`, *Explore's URL*). The
body names the members to fill (default all) and the server:

1. computes each member's need: goal minus their open and completed tasks;
2. pulls up to `sum(need)` candidate ids through `build_where`, ordered
   `completeness_score asc, id` (gaps first, deterministic), hard-capped at 5,000,
   **excluding in the same query** every occurrence that already has a task in this course
   (any status), a completed task in any course, or a live lock;
3. deals them round-robin;
4. inserts the tasks in one transaction and reports how many each member got, and how many
   were short if the filter ran out.

The exclusion must happen inside the DuckDB query, not after it. The completeness flags in
DuckDB never change — enrichment lives only in annotations — so the same filter returns the
same gaps-first records on every run. Filtered afterwards, a capped window would fill with
already-tasked ids after a few top-ups and report a shortfall while the filter still
matched millions, and records already completed would be dealt out again. The query uses
`NOT EXISTS (… ann.course_tasks …)` over the ATTACH, guarded on
`duck.annotations_attached()`; without the ATTACH it falls back to paging the candidates in
batches and filtering each batch against SQLite until the need is met or the filter is
exhausted.

Only ids are stored, so a later data refresh cannot change what was assigned. A record later
removed by `registry.json` leaves a task whose record is gone; the views show it as
unavailable, and it neither counts nor locks anything.

Caps that keep courses from starving other contributors: a member's goal is at most 200; a
course holds at most 2,000 live locks.

### Where lock state is read

`GET /api/occurrences/{id}` is unauthenticated and edge-cached for an hour (`cache.py`).
Lock state in that payload would be up to an hour stale and could not vary by viewer. The
record page instead calls `GET /api/occurrences/{id}/lock`, which stays at the
`private, no-store` default. It returns `{locked, until, can_write}`: `can_write` is computed
from the session when one is sent (true for the assignee, the course's teacher and admins,
and for everyone when there is no live lock), so the page can keep the student's own form
open and disable everyone else's without the response naming anyone. A response to a
request carrying `Authorization` is never public in `cache.py`, so a per-viewer answer
cannot be stored at the edge. The server-side check at write time is what actually enforces
the lock, so a stale page can mislead nobody into a lost edit — they get the 409.

### Students fill names through annotations, not identifications

Creating an identification needs `is_identifier`, which a student will not normally hold.
That does not stop a course aimed at the identification gap: the annotation vocabulary
already carries `annotationScientificName`, `annotationVernacularName` and `taxonRank`
(`extract.PROMPTABLE_FIELDS`), so a student transcribes the name on the label as an
annotation, and an identifier may later turn it into a determination. Completion accepts
either kind of contribution.

### Naming students to their teacher

The teacher view shows each member's name (`public_display_name or display_name`) and ORCID
iD regardless of `show_in_ranking`. This is a deliberate exception to `public_name()`, like
the provider export: the page is visible only to the course's teacher and admins, and the
student consented by joining with the code. The join screen says so. Every public surface,
including the record's lock banner, names nobody.

## Risks / Trade-offs

- **A course can hold up to 2,000 records away from other contributors for up to 60 days.**
  Bounded by the caps; an admin can release a course's locks by archiving it.
- **A student can complete a task with one trivial field.** Phase 2's quality figures are
  the answer, not a stricter completion rule here.
- **Post-then-withdraw.** A completed task stays completed after its contribution is
  withdrawn (see Open Questions); the teacher view shows the contribution as withdrawn.
- **Invite codes leak.** Anyone with the code can join and be assigned work. The teacher
  can remove members and regenerate the code.

## Migration Plan

Additive. A restart creates the tables and columns; there is no data to backfill and nothing
to run after an ETL refresh. Rollback is removing the routes: the tables are inert without
them, and no existing row changes meaning.

## Open Questions

1. **Withdraw after completion.** Proposed: the task stays completed (it records work done),
   and the teacher view marks the contribution withdrawn. Alternative: reopen the task.
2. **Drafts during a lock.** Proposed above: others may save drafts, not post them. If that
   proves confusing, block draft creation too.
3. **Default lock length** without a course due date: 14 days proposed.
4. **Should a curator of the holding institution bypass the lock** for annotating, not only
   for verifying? Proposed: no — verifying covers their authority.
