# Annotation Schema

## Form

### 1. 典藏資訊 (Collection)

| label | tbia field name | type | widget | remarks |
| --- | --- | --- | --- | --- |
| 館號 | `catalogNumber` | string | input | |
| 標本類型 | `typeStatus` | string | select, options(HOLOTYPE/ISOTYPE/LECTOTYPE...) | |

### 2. 採集事件 (Sampling Event)

| label | tbia field name | type | widget | remarks |
| --- | --- | --- | --- | --- |
| 採集者 | `recordedBy` | string | input | |
| 採集號 | `recordNumber` | string | input | |
| 採集日期 | `eventDate` | date | `eventYear` / `eventMonth` / `eventDay` 分開 3 格（月份用 dropdown） | 標準化解析日期為 `std_date` |

### 3. 生物分類 (Taxonomy)

| label | tbia field name | type | widget | remarks |
| --- | --- | --- | --- | --- |
| 學名(抄錄) | `annotationScientificName` | string | input | 來源資料庫使用學名 |
| 中文名(抄錄) | `annotationVernacularName` | string | input | 來源資料庫使用中文名 |
| 分類階層 | `taxonRank` | string | select | |

### 4. 地點 (Locality)

| label | tbia field name | type | widget | remarks |
| --- | --- | --- | --- | --- |
| 採集地 | `locality` | string | input | |
| 座標系統 | `verbatimCoordinateSystem` | string | select, options(TWD 67/TWD 97) | |
| 緯度(抄錄) | `verbatimLatitude` | string | input |  |
| 經度(抄錄) | `verbatimLongitude` | string | input |  |
| 經度 (度分秒) | `annotationLongitudeDMS` | float | input | 4欄位 => select, option(東經/西經), input (度, limit: 0-180), input (分, limit: 0-59), input (秒, limit: 0-59) |
| 緯度 (度分秒) | `annotationLatitudeDMS` | float | input | 4欄位 => select, option(北緯/南緯), input (度, limit: 0-90), input (分, limit: 0-59), input (秒, limit: 0-59) |
| 經度 (十進位) | `annotationLongitudeDecimal` | float | input |  |
| 緯度 (十進位) | `annotationLatitudeDecimal` | float | input |  |
| 海拔下限（公尺） | `annotationMinimumElevationInMeters` | float | input | 單一海拔只填這格；範圍的下限。即 NatureDB 的 `altitude`、DwC 的 `minimumElevationInMeters` |
| 海拔上限（公尺） | `annotationMaximumElevationInMeters` | float | input | 範圍的上限，單一海拔時留空。即 NatureDB 的 `altitude2`、DwC 的 `maximumElevationInMeters`。紀錄頁把兩格合成一列「海拔」 |
| 國家 | `annotationCountry` | string | input | 照標籤所寫抄錄；未寫則留空。即 DwC 的 `country`。紀錄頁每筆都顯示此列，未標註時為「缺漏」 |
| 縣市 | `annotationCounty` | string | input |  |
| 鄉鎮市區 | `annotationMunicipality` | string | input |  |


Note:
- annotation開頭為 tbia 欄位沒有的
- 座標的度分秒, 10進位 可以自動轉換

## Status lifecycle: posting, not review

Nobody reviews a post. iNaturalist's model: a contribution stands the moment it is
made, other people agree or disagree with it, and a record shows the value the
community stands behind — or the one the holding institution's curator verified.

`STATUSES` (`backend/app/models.py`), one-way — there is no path back to `draft`:

```
draft ──> posted ──> withdrawn
```

- `draft` is private working state (annotations only; identifications have none) and
  editable by its author. `POST …/annotations` takes `draft` or `posted` (the default).
- `posted` is public and **immutable**: others agree or disagree with *that* value, so it
  cannot change under them. To change your mind, withdraw it and post again. No one edits
  anyone else's value — not a curator, not an admin.
- `withdrawn` is its author's alone to set (`PATCH {"status": "withdrawn"}`). The row stays
  in the history, struck through, and counts for nothing.
- `reviewed_by` / `reviewed_at` survive as history of the retired review queue and are
  written by nothing.

### The community value (`backend/app/consensus.py`)

One rule, applied per (record, field) for annotations and per record for identifications:

1. Each contributor counts once — their **latest posted** row on the field.
2. Rows are grouped by value: whitespace-collapsed and case-folded; for an identification,
   the TaiCOL `scientific_name_id` when there is one, else the name. **Agreeing is posting
   the same value** (the record page's *Agree* does exactly that), so a vote is a person.
3. A value scores its supporters minus the people who disagree with it.
4. A **verified** row wins outright. Otherwise the highest score above zero wins, ties to
   the newest. Nothing above zero is **disputed**: the record keeps showing the provider's
   own value and says so.

The result is stored, not recomputed per read: `is_current` is true on every row carrying
the shown value (every supporter's), and `consensus.recompute()` runs after anything that
can move it — a post, a withdrawal, a disagreement, a verification. The overlay, the
exports, the ranking and the institution report all read that one column. The record
detail also ships `field_states[field]` (`basis` verified | consensus | disputed,
`shown_id`, `votes`, `disagree`) and `identification_state`, from the same `decide()`.

### Disagreement

`disagreements(kind, target_id, user_id, comment)`, one per person per row, retractable:
`POST|DELETE /api/annotations/{id}/disagree` and `/api/identifications/{id}/disagree`.
Not on your own post (withdraw it instead), only on a posted one, and on an
identification only with the identifier flag — saying a determination is wrong takes the
same standing as making one. A disagreement changes no row; it counts against that value,
and the UI's next step is posting the value you believe.

### Verification and curators

A **curator** is an institution account: an admin links it to one registry code
(`users.institution_code`), and it may verify — and export — only that institution's
records (`backend/app/curation.py`: the code resolves to `tbia_dataset_id`s through
`occurrences.load_registry()`, the record's own `tbia_dataset_id` comes from DuckDB). An
admin may verify anywhere. `POST|DELETE …/{id}/verify`; at most one verified row per
field, so verifying one un-verifies the others. Withdrawing a verified row clears it.

### Exports

`/api/export/provider` and `/api/export/identifications` ship each field's **shown value
once per record** with `basis` = `verified | consensus`; `?basis=verified` takes only
curator-verified values. There is no `merged` status: whether a provider applied a value
is outside the platform, and an export is a snapshot of what the community holds today.

### Moving a store off the review queue

`consensus.migrate_review_queue()` runs at startup, once (a second run finds no old status
and does nothing): `submitted` → `posted`; `accepted` / `merged` → `posted` + verified by
their reviewer; `rejected` → `posted` + a disagreement by the reviewer (or `withdrawn` when
the reviewer was its own author); role `reviewer` → `curator`, with no institution until an
admin sets one. Then `is_current` everywhere. **Back up `annotations.sqlite` first.**

## AI provenance

An AI transcription is a **proposal**, and a proposal is not a contribution. A run
(`transcribe-request` → worker, or `transcribe-now`) stores what it read on the request
that asked for it — `transcribe_requests.result_json`, a serialized `ExtractResponse` —
and writes no annotations. The record page fills the annotation form with it; the
contributor's submit is what creates rows.

Three columns on `annotations` then record what the AI had to do with the value:

| column | meaning |
| --- | --- |
| `source` | `manual` (typed) · `ai` (an AI value kept verbatim) · `mixed` (an AI value edited) |
| `ai_value` | what the AI proposed for this field |
| `ai_confidence` | how sure it was (0–1) |
| `ai_model` | the model, or the two-stage chain, that proposed it |

- **They are sent whether or not the human agreed.** `ai_value == proposed_value` says a
  person read the proposal and kept it; `ai_value != proposed_value` is a correction;
  `ai_value IS NULL` says no AI was involved at all. Only the pair distinguishes them,
  and the middle one — what human judgement actually changed — is the measurement the
  platform exists to produce. Storing only `source` lost it in the edit.
- **Proposals nobody submits are kept too**, in `result_json`. An untouched transcription
  is still evidence of what the model reads off a label, and is the denominator a
  correction rate is measured against.
- Rows written before this (`source="ai"`, no `ai_value`; posted by the review-queue
  migration) are AI output that was contributed in the requester's name by the pipeline
  itself. They are left as they are — real history, open to agreement and disagreement
  like any post — and nothing creates more.

## Licensing

Every annotation carries the terms its contributor released it under —
`LICENSES` (`backend/app/models.py`), as SPDX identifiers so the *version* is
part of the value:

| id | shown as | |
| --- | --- | --- |
| `CC0-1.0` | CC0 1.0 | public domain dedication |
| `CC-BY-4.0` | CC BY 4.0 | attribution |
| `CC-BY-NC-4.0` | CC BY-NC 4.0 | attribution, non-commercial — **the default** |

The rules follow [iNaturalist's][inat], which is the model most of our
contributors will already have met. Three and no more, because the point of the
platform is handing enrichment back to providers and **GBIF ingests only CC0 /
CC BY / CC BY-NC** — iNat's fourth option, all-rights-reserved, would be a
contribution that could never be delivered.

[inat]: https://help.inaturalist.org/en/support/solutions/articles/151000173511-how-do-licenses-work-on-inaturalist-should-i-change-my-licenses

- **Per annotation, with a per-user default.** `users.default_license` seeds the
  picker (Dashboard → *Default licence for your annotations*); the record form
  applies one choice to every field submitted in a click and may override it for
  that submission alone. The stored value is the grant attached to *that work* —
  a provider export has to state the terms it was written under, and a
  contributor may license one record differently from the next.
- **Changing the default is prospective only.** It decides what new annotations
  start on and touches nothing already contributed — the same split iNat draws
  between a default and a bulk relicense (we have no bulk operation; relicensing
  is per annotation, on the record).
- **An absent licence is the contributor's default, never "none".**
  `AnnotationCreate.license` is optional and resolves server-side to
  `user.default_license`, falling back to `DEFAULT_LICENSE`. The SQLite
  `ADD COLUMN` that brings an existing deployment forward backfills
  `CC-BY-NC-4.0`, so work contributed when the form asked for no terms is read
  conservatively rather than as an open grant. An AI transcription raises no licence
  question of its own — it contributes nothing (see *AI provenance*); the terms are
  chosen by the person who submits a value, exactly as for a typed one.
- **Only the contributor may relicense — but at any time, in any status.** Nobody
  may restate someone else's terms; not even an admin inherits that. There is deliberately no
  status past which the licence freezes: what cannot be revoked is the copy a
  provider already took, not the record. Enforced in `PATCH /annotations/{id}`,
  offered in the UI on the contributor's own rows in *Annotation history*.
- The export (`/api/export/provider`) carries `license` and `license_uri` per
  row — the id we store, and the deed URI DwC's `license` term wants. Terms vary
  row by row, so a file cannot be described by one blanket statement. **An export
  is a snapshot**: it states the terms in force when it ran, the delivered file
  keeps them, and a later change shows up in the next export.

## Naming a contributor

Two settings, one rule. `users.show_in_ranking` decides **whether** to name a
contributor and governs **every surface that says who contributed** — not just
the ranking it is named after; `users.public_display_name` decides **as what**.
Both live on the user, both are self-service (`PATCH /api/auth/me`), and the
first is off by default, so a new account is never named without asking.

- **The server withholds the name; it does not ask the UI to hide it.**
  `models.public_name(user)` returns `None` for a user who has not opted in, and
  otherwise `public_display_name or display_name`; every read path calls it: the volunteer ranking
  (`api/volunteers.py`), the dashboard's annotation list and each annotation
  response (`api/annotations.py`), a record's annotation history and its
  transcription queue line (`annotations_store.py`). It matters that this is
  server-side: `GET /api/occurrences/{id}` is unauthenticated and edge-cached,
  so a name left in that payload is published to everyone who asks, whatever
  the page chooses to render.
- **The chosen name is a separate column because `display_name` is ORCID's.**
  The callback overwrites `display_name` from the token response on *every*
  sign-in (`api/auth.py`), so a name edited in place would revert the next time
  its owner signed in. `public_display_name` is null until someone sets one,
  which is why an untouched account is still published exactly as ORCID has it;
  a blank submission clears it back to null rather than storing `""`. Capped at
  60 characters (`api/auth.py:MAX_PUBLIC_NAME`), whitespace collapsed, and
  applied retroactively — it is a name, not a per-annotation byline, so changing
  it renames work already contributed.
- **`contributor_name: null` means "not for publication", never "no
  contributor".** The id always ships (`contributor_id`, `requested_by_id`), and
  `frontend/src/contributors.ts` turns the pair into the same *Unnamed
  contributor #<id>* everywhere — one function, because five separate call sites
  formatting it themselves is how the opt-out came to cover only the ranking.
- **The provider export is deliberately not one of these surfaces.**
  `/api/export/*` ships the ORCID `display_name` unconditionally, honouring
  neither setting. That file is the hand-off to a data provider, where the name
  is the attribution the row's own licence asks for — `CC-BY-4.0` and
  `CC-BY-NC-4.0` both require it, and the contributor chose the licence — and
  the ORCID-verified name is what makes that attribution checkable against an
  iD. A contributor who wants no attribution anywhere releases under `CC0-1.0`.

## Identifications

A **determination** of the specimen — DwC's *Identification* class — is a different thing
from transcribing the label, and is stored differently. The form above records what the
label *says*, one field per `annotations` row, and may be seeded by AI. An identification
records what a person *determines the specimen to be*, and its terms belong together
(`identifiedBy` and `dateIdentified` describe *that* name), so one submission is one row in
`identifications` (`backend/app/models.py:Identification`, annotation store). There is no
AI path into it.

| column | DwC term | |
| --- | --- | --- |
| `scientific_name` | `scientificName` | **required** |
| `taxon_rank` | `taxonRank` | same rank list as the form |
| `identification_qualifier` | `identificationQualifier` | `cf.`, `aff.`, `sp.`, … (free text) |
| `verbatim_identification` | `verbatimIdentification` | not offered in the form (the column and API field remain) |
| `identified_by` | `identifiedBy` | UI prefills the signed-in ORCID name; editable |
| `identified_by_id` | `identifiedByID` | UI prefills `https://orcid.org/<iD>`; editable |
| `date_identified` | `dateIdentified` | ISO 8601: `YYYY`, `YYYY-MM`, `YYYY-MM-DD`, or an interval `a/b`; anything else is a 400 |
| `identification_references` | `identificationReferences` | `\|`-separated |
| `identification_remarks` | `identificationRemarks` | |
| `scientific_name_id` | `scientificNameID` | TaiCOL name URI `https://taicol.tw/name/{name_id}`; only when picked |
| `name_according_to` | `nameAccordingTo` | picked from TaiCOL: `TaiCOL (Catalogue of Life in Taiwan), https://taicol.tw/taxon/{taxon_id}, version {release}`, filled and locked; typed by hand: the contributor's source (a flora, monograph, checklist), **required to post** |

`isAcceptedIdentification` and `identificationVerificationStatus` are deliberately not
stored: which determination is current is the community's (`is_current`), and a curator's
verification is `verified_by` / `verified_at`.

**The name field is a TaiCOL combobox** (`components/TaicolCombobox.tsx` → `app/taicol.py`:
`GET /api/taicol/suggest?q=`, `/taxon/{taxon_id}`, `/tree?parent=`, `/release`, all in
`cache.STATIC_ROUTES`): type to search, or open **Tree** to browse kingdom → … →
species → infraspecific and pick any node (`components/TaicolTree.tsx`, one level per
expand; reopening lands on the picked name). It is still a text field: a hand-typed
name saves with no id.
Picking a suggestion fills the name and rank and attaches `scientific_name_id` +
`name_according_to`; editing the name afterwards drops them, in the form and on
`PATCH` (a new name without a new id clears both). The server accepts only a TaiCOL
name URI as `scientific_name_id`. **A name without an id must say whose concept it
follows**: `name_according_to` is required on create, and on `PATCH … status=posted`
of a legacy draft. Unlinking a picked name clears TaiCOL's
citation; a citation the contributor typed is never overwritten except by a pick.

- **Answered from a dated TaiCOL release.** `make seed-taicol` loads TaiCOL's taxon
  export (`TaiCOL_taxon_YYYYMMDD.csv`, newest in `data/` or `tmp/`) into the reference
  store (`taicol_taxon` + one `taicol_release` row; `app/seed_taicol.py`). The export has
  each taxon's kingdom…genus but no parent id, so the tree is derived: a major rank's
  parent is its deepest filled higher rank, an infraspecific taxon's is its binomial;
  minor ranks (subfamily, tribe, section…) are searchable but are not tree nodes.
  **The file's date is the version** cited in `nameAccordingTo` (`version 2026-10-30`).
- **Live fallback, only while nothing is seeded.** Suggestions then come from the
  endpoint TaiCOL's own catalogue page calls (`/get_autocomplete_taxon_by_solr`,
  undocumented — the documented v2 API matches exact names only) and the picked record
  from `GET /v2/taxon?taxon_id=`; the version is that record's `updated_at`, the best
  TaiCOL publishes live. A failure is a 502 and the form falls back to typing. There is
  no tree without a release.
- Suggestion labels arrive as HTML (`<i>…</i>`) and are parsed server-side into
  italic/roman runs plus common names; nothing from TaiCOL is rendered as markup.

- **No drafts.** An identification is created `posted` — `POST` with any other status
  is a 400, and the form has no *Save draft*. A determination is a short, complete
  statement made in one sitting; unlike a label transcription there is nothing to come
  back to. Rows saved as drafts before this rule keep the old behaviour: private, listed
  only on `/me`, and postable from there (`PATCH status=posted`).
- **The community decides the current one**, exactly as for a field (*The community
  value*, above): agree by posting the same name, disagree with one you think wrong, and
  the institution's curator may verify one. The panel shows it on top.
- **Same workflow, one definition.** Status lifecycle, who may edit, relicense and withdraw
  are `backend/app/workflow.py`, called by both `PATCH /annotations/{id}` and
  `PATCH /identifications/{id}` — so the two kinds of contribution cannot drift apart.
  Licence resolves from `user.default_license` when absent, exactly as for an annotation.
- **Same publication rules.** Legacy drafts never leave their author: they are absent from
  `GET /api/occurrences/{id}` (`identifications_store.list_for_occurrence`) and from other
  users' `GET /api/identifications`. Names go through `public_name`.
- **Routes.** `POST /api/occurrences/{id}/identifications`, `PATCH /api/identifications/{id}`,
  `GET /api/identifications?mine=&occurrence_id=&status=` (authenticated, uncached).
- **Export.** `GET /api/export/identifications?dataset_name=&basis=all|verified&format=json|csv`
  (that institution's curator, or an admin), the current determination once per record
  under DwC's own term names plus `basis`, `tbia_id`,
  `occurrenceID`, `catalogNumber`, `contributor` (the ORCID name, as in the provider
  export), `license`, `license_uri`.
- Not yet counted in the ranking, contributor pages or the institution report.

## Roles and permissions

`ROLES = ("contributor", "curator", "admin")` (`backend/app/models.py`). Assigned at first
ORCID sign-in: an iD listed in `ORCID_ADMIN_IDS` gets `admin`, everyone else
`contributor` (`backend/app/api/auth.py`). An admin changes a role on `/admin/users`. The
role is read from SQLite on every request, so a change takes effect immediately.

| Action | contributor | curator | admin |
| --- | --- | --- | --- |
| Browse / search / view records | ✅ | ✅ | ✅ |
| AI transcription (request, paste, extract) | ✅ | ✅ | ✅ |
| Post an annotation (or save a draft) | ✅ | ✅ | ✅ |
| Edit **own** draft | ✅ | ✅ | ✅ |
| Edit a **posted** value (anyone's, own included) | ❌ | ❌ | ❌ |
| Withdraw **own** post | ✅ | ✅ | ✅ |
| Agree / disagree with someone else's post | ✅ | ✅ | ✅ |
| Set the licence on **own** contribution, in any status | ✅ | ✅ | ✅ |
| Set the licence on **anyone else's** | ❌ | ❌ | ❌ |
| Verify a value | ❌ | own institution | ✅ |
| Export (provider, identifications, institution CSV) | ❌ | own institution | ✅ |
| Post / disagree with an **identification** | identifier flag | identifier flag | ✅ |
| Run a course (assign records, set goals) | teacher flag | teacher flag | ✅ |
| Post on a record assigned to someone else's course | until the lock date | until the lock date | ✅ |
| Set role, institution, identifier or teacher flag | ❌ | ❌ | ✅ |

### The identifier flag

`users.is_identifier` is a **flag beside the role, not a fourth role**: a contributor or a
curator may hold it, and an admin may always identify without it
(`workflow.can_identify`). It gates posting a determination and disagreeing with one —
403 `Identifier status required` otherwise — because transcribing what a label says needs
no standing, while saying what the specimen *is* does. Verifying identifications is the
curator's, so a curator without the flag verifies them but cannot add one.

- **Only an admin sets it**, on **`/admin/users`** (`frontend/src/pages/AdminUsers.tsx`,
  linked from the admin section of `/me` and the account menu). `PATCH /api/auth/me` does
  not accept it.

### `/admin/users`

Admin-only (`require_role("admin")`, `backend/app/api/users.py`):

| endpoint | |
| --- | --- |
| `GET /api/admin/users?q=&role=&identifiers=&sort=&limit=&offset=` | `q` matches ORCID name, public name, iD or email. `sort` ∈ `name`, `created`, `last_login`, `annotations`, `identifications`; a leading `-` reverses it (counts and dates start most-first). Each row carries `n_annotations` / `n_identifications` (posted) and their `_current` counts (posts carrying the shown value). |
| `GET /api/admin/users/{id}` | the same row, per-status counts for annotations and identifications **including drafts**, and the 20 latest non-draft identifications |
| `PATCH /api/admin/users/{id}` | any of `{"role", "institution_code", "is_identifier", "is_teacher"}`. `institution_code` must resolve in the registry (`""` clears it). An admin cannot change their own role. |

- **Drafts are counted, never listed — even for an admin.** *Drafts are private* means
  their author's alone, and an exception for admins would make that promise conditional.
- **A curator needs an institution.** Without one it verifies and exports nothing; the
  page flags it. Demoting a curator leaves their verifications standing — they were true
  statements when made.
- **`users.last_login_at`** is stamped on every ORCID callback and dev login. It is null
  for anyone who has not signed in since the column was added, and only admins see it.
- The page selects a user as `?u=<id>`, so a user's detail can be linked to. The public
  contributions are a link away at `/contributors/<id>`.
- **The identifier flag is off by default**, including for every user who existed before
  it (the `ADD COLUMN` backfills `0`). The demo contributor holds it and the demo curator
  does not.
- **Withdrawing the flag stops new identifications only.** What the person already
  identified stays theirs.
- The record page shows a non-identifier a note in place of the form, telling them to
  contact a site admin for the flag (`canIdentify` in `IdentificationPanel.tsx`). The
  preview's *+ Add identification* button stays for them and opens on that note, so the
  feature is never invisible — UI only; the API is the authority.

Note:
- **`admin` grants one thing beyond any curator: the AI transcription route.**
  `require_role` lets an admin through every gate (`backend/app/auth.py`), and
  `PUT /api/transcribe/config` is the one endpoint only they reach — it sets
  `policy.transcribe_route` for the whole system, and under `now` a contributor's
  click spends a vision call inside their own request, so it is a spending
  decision. `POST /occurrences/{id}/transcribe-now` follows from it: an admin
  always, everyone else exactly while that route is `now`.
- The frontend's Verify button (`useCanVerify` in `components/Community.tsx`) and the
  report's curator controls are UI convenience only; the API is the authority.

## Courses and assignments

A teacher assigns a class of students records to transcribe, each with a goal — NatureDB's
`VolunteerTask`, adapted so a hold on a record always ends by a known date
(`backend/app/assignments.py`, `api/courses.py`, `frontend/src/pages/Courses.tsx`; the
plan is `openspec/changes/add-course-assignments/`). Called **course** in code because
`class` is a Darwin Core column; the UI says 班級課程.

- **The teacher flag**, `users.is_teacher`, sits beside the role like the identifier flag
  and is set only by an admin on `/admin/users`. Admins may always teach.
- **Joining** is by invite code (`/join/<code>`). It is the student's consent to the
  teacher seeing their name, ORCID iD and progress, and the join screen says so.
- **Assigning** re-runs Explore's own filter (`POST /api/courses/{id}/assign?<Explore
  query>`) and tops each student up to their goal (at most 200), gaps first. A record that
  already has a task in this course, or is open (even past its lock date) or done in any
  course, is never dealt out again. An abandoned course therefore holds its unfinished
  records back from other courses until it is archived. That exclusion is inside the DuckDB query (`NOT EXISTS` over `ann.course_tasks`),
  because the completeness flags never change: filtered afterwards, a re-run would hand
  out the same records. A course holds at most 2,000 live locks.
- **Work a source's own volunteers have is skipped too.** NatureDB runs volunteer tasks
  on PPI, so a PPI record with a NatureDB task, completed or still assigned, is never
  dealt out (`app/source_tasks.py`): two systems on one sheet is the collision course
  locks exist to stop. The list is a small file the source exports, named by the
  registry entry's `local.tasks_file`, not a store column — tasks change daily and the
  store is rebuilt rarely. Only assignment reads it; the record stays open to anyone
  who finds it, as it is in NatureDB.

### The lock

An open task locks its record until `locked_until`: the course's due date, else 14 days,
never more than 60 days ahead. **Nothing releases it**: it is live only while the task is
open and the date is in the future, so a forgotten lock simply ends. It also ends at once
when the student posts on the record (which completes the task), gives the task back, or
the teacher releases, reassigns (a new lock for the new student), removes the member, or
archives the course.

While it is live, everyone but the student, the course's teacher and admins gets **409**
(the detail gives the date and names nobody) on:

- posting an annotation, or posting a draft (a draft saved before the lock may not post
  during it)
- creating an identification
- `transcribe-request` and `transcribe-now`

It never blocks agreeing (posting the same value someone already posted on that field,
normalised as `consensus.value_key` does, which is how Agree works), disagreeing, verifying, withdrawing, relicensing (only the
contributor may relicense, at any time, in any status), saving a private draft, or the
extract endpoints, which write nothing. Posted values are immutable anyway (*Status
lifecycle*), so there is no "edit" to guard. Every check goes through
`assignments.check_unlocked`.

Lock state is served by `GET /api/occurrences/{id}/lock` → `{locked, until, can_write}`,
`private, no-store`, never by the edge-cached record payload: it would be an hour stale
there and could not differ per viewer. `can_write` comes from the session, so the
student's own form stays open.

### Naming students to their teacher

The teacher's course page names each member (`public_display_name or display_name`) and
shows their ORCID iD whether or not they opted in to being named. Like the provider export,
this is a deliberate exception to `public_name()`: only the course's teacher and admins see
it, and the student agreed when joining. Every public surface, the lock banner included,
names nobody.

### Completion

A task completes when its student **posts** an annotation or an identification on the
record (a draft does not count). The same transaction stamps `completed_at` and sets the
row's `course_task_id`, which is how a course counts work done for it rather than
everything the student ever did on those records. An expired open task still completes
when its student posts. A completed task stays completed if the contribution is later
withdrawn.
