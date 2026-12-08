## 1. Schema

- [x] 1.1 Add `Course`, `CourseMember`, `CourseTask` to `app/models.py` on `Base` (annotations store), with the columns and indexes in design.md; `CourseTask.occurrence_id` is a plain string, not an FK
- [x] 1.2 Add `users.is_teacher BOOLEAN DEFAULT 0`, `annotations.course_task_id INTEGER` and `identifications.course_task_id INTEGER` to the `_add_columns()` list in `app/db.py`
- [x] 1.3 Invite codes: random, unambiguous characters (no 0/O/1/l), unique; a helper to generate and regenerate

## 2. Lock policy — `app/assignments.py`

- [x] 2.1 `live_lock(db, occurrence_id)` — the open task with `locked_until > now`, compared in SQL as UTC; at most one. Archiving a course and removing a member *return* their open tasks (`return_open_tasks`), which is what ends those locks — no join on `courses.archived` needed
- [x] 2.2 `check_unlocked(db, occurrence_id, user)` — 409 with the end date, no assignee; passes the assignee, the course owner and admins
- [x] 2.3 `lock_end(course, now)` — due date, else +14 days, capped at +60 days
- [x] 2.4 `complete_for(db, occurrence_id, user, row)` — if the user holds an open task there, complete it, stamp `completed_at`, set `row.course_task_id`
- [x] 2.5 Tests: naive/aware datetime round-trip through SQLite in both directions; a `locked_until` in the past does not lock

## 3. Guard the write endpoints

- [x] 3.1 `POST /occurrences/{id}/annotations`: `check_unlocked` when `status=posted`; then `complete_for` on post
- [x] 3.2 `PATCH /annotations/{id}`: `check_unlocked` on draft → posted, then `complete_for`; license, withdraw and note-only paths untouched. Posted values are immutable (`workflow.check_content_edit`), so there is no posted-value edit to guard
- [x] 3.3 `POST /occurrences/{id}/identifications`: `check_unlocked`, then `complete_for`. Identifications have no drafts and posted ones are immutable, so `PATCH /identifications/{id}` needs no guard
- [x] 3.4 `transcribe-request` and `transcribe-now`: `check_unlocked`
- [x] 3.5 Leave disagree, verify, withdraw, relicense, `extract` and `extract-paste` unguarded
- [x] 3.6 Tests: 409 on each blocked endpoint for a stranger; allowed for assignee, course owner, admin; each exempt endpoint allowed for a stranger during a lock; expired lock allows everyone; 409 detail contains no name or user id

## 4. Courses API — `app/api/courses.py`

- [x] 4.1 Register `"courses"` in `main.py`'s router tuple
- [x] 4.2 `POST /api/courses` (teacher or admin); `GET /api/courses` (owned and joined); `GET /api/courses/{id}` (owner/admin: members, goals, counts, tasks; member: their own)
- [x] 4.3 `PATCH /api/courses/{id}` — title, due date, archive (archiving ends all its locks); `POST /api/courses/{id}/invite-code` regenerates
- [x] 4.4 `POST /api/courses/join` with the code — idempotent
- [x] 4.5 `PATCH /api/courses/{id}/members/{user_id}` goal (≤ 200); `DELETE` removes the member and returns their open tasks
- [x] 4.6 `POST /api/courses/{id}/assign` with `Depends(filters_dep)` — need per member; candidate pull via `build_where` ordered `completeness_score asc, id`, capped at 5,000, excluding **in the DuckDB query** (`NOT EXISTS` over `ann.course_tasks`, guarded on `duck.annotations_attached()`) any record with a task in this course, a completed task anywhere, or a live lock; batched SQLite fallback without the ATTACH; round-robin; 2,000 live-lock course cap; one transaction; report given/short per member
- [x] 4.7 `GET /api/me/tasks`; `POST /api/tasks/{id}/return` (assignee or owner); `PATCH /api/tasks/{id}` reassign / extend (≤ 60 days) / release (owner or admin)
- [x] 4.8 `GET /api/occurrences/{id}/lock` — `{locked, until, can_write}`; `can_write` from the session if one is sent, never a name or user id
- [x] 4.9 Keep every route above out of `cache.py`'s `STATIC_ROUTES` and `LIVE_ROUTES`; add a test that `/lock` is `no-store`
- [x] 4.10 `PATCH /api/users/{id}` accepts `is_teacher` (admin only), alongside `is_identifier`
- [x] 4.11 Tests: membership and 403s; goal cap; assignment top-up, shortfall, no double lock, course cap; a second run after completions assigns new records, never a completed one, and is not short while the filter still has untasked records; both the ATTACH and the fallback path; reassign moves the lock; return/remove/archive end locks; completion counts only rows with `course_task_id`; tests mint JWTs with `conftest.auth_header`

## 5. Frontend

- [x] 5.1 Types and client calls in `api/types.ts` / `api/client.ts`
- [x] 5.2 `/admin/users`: a teacher toggle beside the identifier toggle
- [x] 5.3 `/courses` (teacher: list and create) and `/courses/:id` (members, goals, counts, tasks, reassign/extend/release, invite code)
- [x] 5.4 `/join/:code`: the consent sentence, then join
- [x] 5.5 Explore: "Assign to course" for teachers, sending the current query string as is — through `exploreUrl()`/`filtersToParams`, never a hand-built query
- [x] 5.6 `/me`: "My tasks" — open, expired, completed; lock dates; progress against the goal; give back
- [x] 5.7 Record page: lock banner from `/lock`; disable the contribution form when `can_write` is false (the assignee's own form stays open); show the 409 detail if a submit races the lock
- [x] 5.8 i18n keys in both `en` and `zh` (班級 / course, 任務 / task, 目標 / goal, 鎖定至 / locked until)
- [x] 5.9 Browser test in `frontend/tests/` on `cdp.mjs`: a locked record shows the banner and a disabled form for a stranger; writes data, so gated like `identification.mjs`

## 6. Docs

- [x] 6.1 *Courses and assignments* section in `docs/annotation-schema.md`: the lock rules, the never-blocked list, completion, and the teacher-view naming exception to `public_name()`
- [x] 6.2 One line in root `CLAUDE.md` *Conventions*: assignment locks are checked only through `assignments.check_unlocked`, and lock state never goes into the cached occurrence payload
