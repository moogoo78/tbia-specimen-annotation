export interface OccurrenceRow {
  id: string;
  catalog_number: string | null;
  /** "HAST:147549" — the citable form, built server-side (search.CATALOG_REF_EXPR). */
  catalog_ref?: string | null;
  scientific_name: string | null;
  name_author: string | null;
  common_name_c: string | null;
  family: string | null;
  genus: string | null;
  taxon_rank: string | null;
  bio_group: string | null;
  kingdom_c: string | null;
  county: string | null;
  locality: string | null;
  standard_latitude: number | null;
  standard_longitude: number | null;
  standard_date: string | null;
  year: number | null;
  type_status: string | null;
  dataset_name: string | null;
  // Who holds the specimen, from the registry (backend/ingest/build.py), not
  // from the export. `institution_code` is the holding body — BRMAS, NMNS —
  // which is coarser than the collection: HAST and ASIZ are both BRMAS, and
  // the collection's own code is `dataset_code`, not carried on a list row.
  institution_code: string | null;
  institution_name: string | null;
  recorded_by: string | null;
  record_number: string | null;
  has_coordinates: boolean;
  has_date: boolean;
  has_identification: boolean;
  has_media: boolean;
  completeness_score: number;
  thumbnail: string | null;
}

/** One rung of a record's image-size ladder (see backend/app/media.py). The URLs
 *  arrive already rewritten — the browser never builds one, so a size means the
 *  same thing here as it does to the transcription pipeline. */
export interface MediaSize {
  size: string;          // the source's own suffix: "m" | "l" | "x" | "o" for HAST
  long_edge: number;     // real pixels on the long edge, measured
  canonical: boolean;    // the rendition TBIA's export itself ships
  urls: string[];        // parallel to `media`, same order
}

export interface OccurrenceDetail extends OccurrenceRow {
  [key: string]: unknown;
  media: string[];
  /** Larger/smaller renditions of `media`, when the source publishes them.
   *  Empty for every source without a rule — the gallery then just shows `media`. */
  media_sizes: MediaSize[];
  annotations: Annotation[];
  /** Per field, how its shown value was reached (absent = nothing posted). */
  field_states: Record<string, FieldState>;
  /** Determinations people have made of this specimen (never drafts). */
  identifications: Identification[];
  /** How the current determination was reached; null = none posted. */
  identification_state: FieldState | null;
  /** Most recent AI transcription request for this record (null = never queued). */
  transcribe: TranscribeState | null;
}

export interface TranscribeState {
  id: number;
  status: "pending" | "done" | "failed" | string;
  /** What the run read — the proposal, not a contribution. Empty while pending,
   *  on a failure, and for runs processed before results were stored (those
   *  wrote `ai` annotations, which are still in the record's history). */
  fields: ExtractedField[];
  model: string | null;
  service: string | null;
  // Named only if the requester opted in (users.show_in_ranking); the id is
  // always here, so an opted-out requester still reads "Unnamed contributor #<id>".
  requested_by: string | null;
  requested_by_id: number | null;
  created: string | null;
  processed_at: string | null;
  error: string | null;
}

export interface SearchResult {
  total: number;
  items: OccurrenceRow[];
  limit: number;
  offset: number;
}

/** A random draw from the rows matching a filter (GET /api/occurrences/queue).
 *  `total` is the pool drawn from, not the size of the draw — the landing page
 *  shows how many records are waiting behind the ones on screen. There is no
 *  `offset`: a random sample has no order to page through. */
export interface QueueResult {
  total: number;
  items: OccurrenceRow[];
  limit: number;
}

export interface FacetValue { value: string; count: number; }
export interface FacetResult {
  bio_group: FacetValue[];
  kingdom_c: FacetValue[];
  county: FacetValue[];
  taxon_rank: FacetValue[];
  basis_of_record: FacetValue[];
  type_status: FacetValue[];
  completeness: {
    missing_coordinates: number;
    missing_date: number;
    missing_identification: number;
    has_media: number;
    total: number;
  };
}

export interface Dataset {
  dataset_name: string;
  tbia_dataset_id: string | null;
  rights_holder: string | null;
  institution_code: string | null;
  n_records: number;
  n_identified: number;
  n_georeferenced: number;
  n_dated: number;
  n_with_media: number;
  avg_completeness: number;
}

export interface Annotation {
  id: number;
  occurrence_id: string;
  dataset_name: string | null;
  field: string;
  original_value: string | null;
  proposed_value: string | null;
  /** manual (typed) | ai (an AI proposal kept verbatim) | mixed (edited). */
  source: string;
  /** What the AI proposed for this field. Equal to `proposed_value` means the
   *  contributor agreed with it; different means they corrected it; null means
   *  no AI was involved. */
  ai_value: string | null;
  ai_confidence: number | null;
  ai_model: string | null;
  note: string | null;
  status: string;
  license: string;
  contributor_id: number;
  contributor_name: string | null;
  /** Carries the field's shown value — verified, or the community's
   *  (backend app/consensus.py). Never computed in the browser. */
  is_current: boolean;
  verified_by: number | null;
  verified_at: string | null;
  /** Present on a record's history (and single-row responses). */
  disagreements?: Disagreement[];
  created: string;
  modified: string;
}

/** Contribution states: nobody reviews a post. */
export type ContributionStatus = "draft" | "posted" | "withdrawn";

/** Someone saying a posted value is wrong. `user_name` null = not opted in. */
export interface Disagreement {
  user_id: number;
  user_name: string | null;
  comment: string | null;
  created: string | null;
}

/** How a field's shown value was reached. `disputed`: nobody's value scores
 *  above zero, so the record keeps the provider's own. */
export interface FieldState {
  basis: "verified" | "consensus" | "disputed";
  shown_id: number | null;
  votes: number;
  disagree: number;
  n_values: number;
}

/** An annotation with its specimen put back beside it. The occurrence lives in
 *  DuckDB and the annotation in SQLite, so these two arrive from a lookup the
 *  server does per page — null when the store no longer holds the record. */
export interface Contribution extends Annotation {
  scientific_name: string | null;
  catalog_number: string | null;
  /** "HAST:147549" — the citable form, built server-side (search.CATALOG_REF_EXPR). */
  catalog_ref?: string | null;
}

/** One contributor's public standing. `name` null means the name is withheld
 *  (`users.show_in_ranking`), never that there is no contributor — render it
 *  through `contributorLabel`. The ORCID iD travels with the name or not at
 *  all. */
export interface ContributorProfile {
  user_id: number;
  name: string | null;
  anonymous: boolean;
  orcid: string | null;
  /** Posts they still stand behind, and those the records now show. */
  n_posted: number;
  n_current: number;
  n_records: number;
  first: string | null;
  last: string | null;
}

export interface ContributionPage {
  total: number;
  items: Contribution[];
  limit: number;
  offset: number;
}

/** Per-status totals over *all* of the signed-in contributor's rows, not just
 *  the page — keyed by status, plus `total`. */
export type ContributionSummary = Record<string, number>;

export interface ExtractedField { field: string; value: string; confidence: number; }
export interface ExtractResponse {
  occurrence_id: string;
  // Every image the transcription read — a record's media are views of one
  // specimen, so they go into one request and yield one set of fields.
  image_urls: string[];
  model: string;
  service?: string | null;
  extracted_at?: string | null;
  fields: ExtractedField[];
}
export interface ExtractPromptResponse {
  occurrence_id: string;
  image_urls: string[];
  target_fields: string[];
  prompt: string;
}

export interface TranscribeRequest {
  id: number;
  occurrence_id: string;
  contributor_id: number;
  created: string;
  notified: boolean;
  // Queued requests come back pending / 0 — the worker moves them later. The
  // admin-only run-now route has already processed the request by the time it
  // answers, so these carry its outcome.
  status: "pending" | "done" | "failed" | string;
  processed_at: string | null;
  error: string | null;
  /** Fields the transcription read. Not annotations: a run contributes nothing,
   *  it proposes — the form is where a person turns a proposal into work. */
  n_fields: number;
}

export interface TranscribeOptions {
  mode?: "single" | "two_stage";
  ocr_model?: string;
  field_model?: string;
}

/** What the server's "auto" preset resolves to (GET /api/transcribe/config). */
export type TranscribeRoute = "queue" | "now";

export interface TranscribeConfig {
  mode: "single" | "two_stage" | string;
  ocr_model: string | null;
  field_model: string;
  // System-wide and admin-set: what *every* user's transcribe click does. Not a
  // per-user preference — the server enforces the same value it reports here.
  route: TranscribeRoute;
}

export interface DevUser { email: string; display_name: string; role: string; }
export interface DevLoginConfig { enabled: boolean; users: DevUser[]; }

// `display_name` is ORCID's and is refreshed from it at every sign-in;
// `public_display_name` is the name the user chose to be published under,
// null meaning "use the ORCID one". Only the pair's *result* is ever public.
export interface User { id: number; orcid?: string | null; email?: string | null; display_name: string; public_display_name?: string | null; role: string; institution_code?: string | null; is_identifier?: boolean; is_teacher?: boolean; show_in_ranking?: boolean; default_license?: string; }

// A user as the admin user list shows it (GET /api/admin/users).
export interface AdminUser {
  id: number; orcid?: string | null; email?: string | null; display_name: string;
  public_display_name?: string | null; show_in_ranking: boolean; role: string; is_identifier: boolean;
  /** May run courses (backend app/assignments.py). */
  is_teacher: boolean;
  /** The registry code a curator speaks for (e.g. HAST); null = none. */
  institution_code?: string | null;
  created?: string | null; last_login_at?: string | null;
  // Posted rows; "current" = those carrying their field's shown value.
  n_annotations: number; n_annotations_current: number;
  n_identifications: number; n_identifications_current: number;
}
export type Role = "contributor" | "curator" | "admin";
export interface AdminUserPatch { role?: Role; institution_code?: string; is_identifier?: boolean; is_teacher?: boolean }
export type AdminUserSort = "name" | "created" | "last_login" | "annotations" | "identifications";
// GET /api/admin/users/{id}. Drafts are counted in the by-status maps, never listed.
export interface AdminUserDetail {
  user: AdminUser;
  annotations_by_status: Record<string, number>;
  identifications_by_status: Record<string, number>;
  recent_identifications: Identification[];
}

// A row of the public volunteer ranking. `name` is null unless the volunteer
// opted in — render `Contributor #<user_id>` in that case.
export interface Volunteer {
  rank: number;
  user_id: number;
  name: string | null;
  anonymous: boolean;
  n_posted: number;
  n_current: number;
  n_records: number;
}
export type VolunteerRange = "all" | "month";

// A collecting trip: a run of days separated by more than the gap.
export interface Trip {
  start: string; end: string;
  n_days: number; n_records: number; n_mapped: number;
  place: string | null;
}
// One participant in a documented sampling event. `collector_id` is null when
// the name matches no collector in our store — common for 19th-century
// botanists, whose material never reached a TBIA dataset.
export interface SamplingEventActor {
  recorded_by: string;          // DwC recordedBy, verbatim from 植物分類學者
  nationality: string;          // 國籍, verbatim
  position: number;             // order the source lists them in
  collector_id: number | null;
  collector_label?: string | null;
}

// A collecting event as documented in published literature — the upper,
// curated counterpart to the `Trip`s derived from record dates above. It
// asserts no link to any specimen; overlap with a trip is context, not
// provenance.
export interface SamplingEvent {
  id: number;
  event_date: string;           // DwC eventDate — "1854" or "1861/1866"
  verbatim_event_date: string;  // DwC verbatimEventDate — the 年代 cell as printed
  year_start: number;
  year_end: number;
  verbatim_locality: string;    // DwC verbatimLocality
  event_remarks: string;        // DwC eventRemarks — the 標本存放處 column
  location_according_to: string;// DwC locationAccordingTo — the chronology's citation
  narrative: string;            // the full 主要記事 text
  source_page?: number;
  seq?: number;
  actors: SamplingEventActor[];
}

// ── curated stories ─────────────────────────────────────────────────────────
// A hand-transcribed narrative (data/story_*.json) served back with the numbers
// the occurrence store can answer for it. Counts are queries by collector +
// date window or by species name — never a stored link to a record.

export interface StorySpecies {
  name: string;            // binomial; "" when the source gives only a Chinese name
  authorship?: string;
  name_zh?: string;
  origin?: string;         // for species the story only illustrates
  n_records: number;
}

export interface StoryTrip {
  seq: number;
  verbatim_date: string;   // the heading as printed, e.g. "2011.10.24–11.06"
  date_start: string;
  date_end: string;
  precision: "day" | "month";
  narrative: string;
  // Resolved against the collector table where possible; a miss stays plain
  // text — several party members are overseas hosts with no records here.
  party?: {
    name: string; name_en?: string;
    collector_id?: number | null; collector_label?: string | null;
  }[];
  notes?: { date?: string; text: string }[];
  n_records: number;
}

export interface StoryRegion {
  key: string;
  name: string;            // 中文, verbatim
  name_en: string;
  summary?: string;
  species_heading?: string;
  trips: StoryTrip[];
  species: StorySpecies[];
}

export interface Story {
  key: string;
  source: { title?: string; citation?: string; url?: string };
  subject: {
    name: string; name_en?: string; abbreviation?: string;
    collector: { id: number; label: string; n_records: number } | null;
  };
  focus: { genus?: string; name_zh?: string; records: number; genus_only: number };
  regions: StoryRegion[];
  totals: {
    regions: number; trips: number; species: number;
    trip_records: number; species_records: number; species_present: number;
  };
}

export interface StoryIndexEntry {
  key: string;
  title: string;
  subject: { name: string; name_en?: string };
  n_regions: number;
  n_trips: number;
  n_species: number;
}

export interface Career {
  collector: { id: number; name: string; name_en: string; label: string };
  gap: number;   // idle days that end a trip — the threshold actually used

  summary: {
    n_records: number; n_dated: number; n_undated: number; n_geo: number;
    n_days: number; n_trips: number; year_min: number | null; year_max: number | null;
  };
  years: { year: number; count: number; mapped: number }[];
  trips: Trip[];
  // Chronology entries naming this collector. Reported beside `trips`, never
  // merged into them — the two answer different questions.
  reference_events: SamplingEvent[];
}

export interface Collector {
  id: number;
  name: string;       // 中文 (may be "")
  name_en: string;    // romanized (may be "")
  label: string;      // "name name_en" for display
  n_records: number;
}

// A row of the browsable collector index, counts rolled up from the occurrence
// store rather than the seeded total.
export interface CollectorBoardRow extends Collector {
  n_geo: number;
  n_unmapped: number;
  mapped_pct: number;
  year_min: number | null;
  year_max: number | null;
  n_aliases: number;
}
export type CollectorSort = "records" | "gap" | "recent" | "random";
export interface CollectorBoard {
  total: number;      // collectors matching the current filters
  items: CollectorBoardRow[];
  limit: number;
  offset: number;
  totals: { collectors: number; records: number; mapped: number };  // unfiltered
}

// The taxonomic index. A row is a *name as the store holds it*, not a resolved
// taxon: synonyms are not merged, spelling variants stay separate, and a name
// used under two kingdoms is one row (n_kingdoms > 1) covering every record
// carrying the string.
export interface SpeciesRow {
  name: string;
  n_records: number;
  n_identified: number;   // records flagged has_identification (rank species-or-below)
  taxon_rank: string;
  family: string | null;
  genus: string | null;
  kingdom_c: string | null;
  common_name_c: string;
  n_counties: number;
  n_kingdoms: number;
  year_min: number | null;
  year_max: number | null;
  n_geo: number;
  n_media: number;
  n_type: number;
}
export type SpeciesScope = "species" | "all";
export type SpeciesSort = "records" | "name";
export interface SpeciesList {
  total: number;      // names matching the current scope + search
  items: SpeciesRow[];
  limit: number;
  offset: number;
  scope: SpeciesScope;
  totals: { names: number; records: number };  // the whole index
}

export interface RegistryDataset { code?: string; name: string; groups: string[]; gbif?: string; }
export interface RegistryEntry { name: string; datasets: Record<string, RegistryDataset>; }
export interface Registry {
  institutions: Record<string, RegistryEntry>;
  aggregators: Record<string, RegistryEntry>;
}
export type SourceKind = "institutions" | "aggregators";

export interface Filters {
  q?: string;
  bio_group: string[];
  kingdom_c: string[];
  county: string[];
  taxon_rank: string[];
  scientific_name: string[];   // exact match — the species index's link into Explore
  basis_of_record: string[];
  type_status: string[];
  dataset_name: string[];
  tbia_dataset_id: string[];
  collector_id: number[];
  /** "Kingdom/rank/Name", ORed — backend app/taxa.py. */
  taxon: string[];
  record_number_from?: number;
  record_number_to?: number;
  record_number?: string;
  /** Specimen lookup — "HAST 334", "A:0023434", or a bare number. search.py's `_catalog_clause`. */
  catalog?: string;
  missing_coordinates: boolean;
  missing_date: boolean;
  missing_identification: boolean;
  has_media: boolean;
  year_from?: number;
  year_to?: number;
  date_from?: string;
  date_to?: string;
  bbox?: string;
}

/** A node of the taxon tree (`/api/taxa/children`, `/api/taxa/search`). */
export interface TaxonNode {
  key: string;
  kingdom: string;
  rank: "kingdom" | "phylum" | "class" | "order" | "family" | "genus" | "species";
  name: string;
  name_c: string | null;
  n: number;
  has_children: boolean;
  /** Search results only: ancestors, nearest first. */
  lineage?: string[];
}

// A facet value meaning "the column is empty" — search.py's NONE_VALUE.
export const NONE_VALUE = "__none__";

export const emptyFilters = (): Filters => ({
  bio_group: [], kingdom_c: [], county: [], taxon_rank: [], scientific_name: [],
  basis_of_record: [], type_status: [], dataset_name: [], tbia_dataset_id: [],
  collector_id: [], taxon: [],
  missing_coordinates: false, missing_date: false,
  missing_identification: false, has_media: false,
});

// ── Institution annotation report (api/reports.py) ────────────────────────
/** Per-state counts. `draft` is never present: the report is public.
 *  consensus = the community value, not yet verified (the curator's queue);
 *  other = a posted value that is not the shown one. */
export interface ReportStatusCounts {
  verified: number; consensus: number; other: number; withdrawn: number; total: number;
}
export type ReportState = Exclude<keyof ReportStatusCounts, "total">;

export interface ReportIndexRow {
  kind: SourceKind; code: string; name: string;
  n_annotations: number; n_records: number; by_state: ReportStatusCounts;
}

export interface InstitutionReport {
  kind: SourceKind; code: string; name: string;
  n_datasets: number;
  /** Distinct annotated records, and how many hold an unverified community value. */
  n_records: number; n_records_unverified: number;
  by_state: ReportStatusCounts;
  by_field: (ReportStatusCounts & { field: string })[];
  by_dataset: (ReportStatusCounts & { tbia_dataset_id: string; dataset_name: string | null; n_records: number })[];
  /** `contributor_name` null = not opted in to being named (models.public_name). */
  contributors: { contributor_id: number; contributor_name: string | null; n_annotations: number }[];
  last_activity: string | null;
}

export interface ReportRecord {
  occurrence_id: string;
  catalog_number: string | null;
  /** "HAST:147549" — the citable form, built server-side (search.CATALOG_REF_EXPR). */
  catalog_ref?: string | null;
  scientific_name: string | null;
  dataset_name: string | null;
  tbia_dataset_id: string | null;
  thumbnail: string | null;
  n_media: number;
  n_annotations: number;
  /** Counts only the annotations matching the list's filters. */
  by_state: ReportStatusCounts;
  fields: string[];
  last_modified: string | null;
}

export interface ReportFilters { state?: ReportState; field?: string; tbia_dataset_id?: string }

/** One determination of a specimen — DwC's Identification class. A person's
 *  judgement, never a transcription (backend/app/models.py `Identification`).
 *  Same workflow and naming rules as an `Annotation`. */
export interface IdentificationTerms {
  scientific_name: string;
  taxon_rank: string | null;
  identification_qualifier: string | null;
  verbatim_identification: string | null;
  identified_by: string | null;
  identified_by_id: string | null;
  date_identified: string | null;
  identification_references: string | null;
  identification_remarks: string | null;
  /** Set only when the name was picked from TaiCOL. */
  scientific_name_id: string | null;
  name_according_to: string | null;
}

/** A TaiCOL name suggestion (backend/app/taicol.py). The label arrives as
 *  italic/roman runs, never as HTML. */
export interface TaicolSuggestion {
  taxon_id: string;
  name: string;
  name_parts: { text: string; italic: boolean }[];
  common_names: string[];
  /** Present when answered from the loaded release (not the live fallback). */
  rank?: string;
  family?: string;
  family_c?: string;
}

/** One node of the TaiCOL tree (local release only). */
export interface TaicolNode extends TaicolSuggestion {
  rank: string;
  n_children: number;
  n_species: number;
}

export interface TaicolRelease { version: string; source_file: string; n_taxa: number; }

/** The TaiCOL taxon a person picked, with the two DwC terms already built. */
export interface TaicolTaxon {
  taxon_id: string;
  name_id: number | null;
  scientific_name: string;
  name_author: string;
  taxon_rank: string | null;
  kingdom: string | null;
  common_name_c: string | null;
  taxon_status: string | null;
  version: string;
  scientific_name_id: string | null;
  name_according_to: string;
  taxon_uri: string;
  /** Ancestor ids, root first — empty on the live fallback. */
  path: string[];
  source: "release" | "live";
}

export interface Identification extends IdentificationTerms {
  id: number;
  occurrence_id: string;
  dataset_name: string | null;
  status: string;
  license: string;
  contributor_id: number;
  /** null = not for publication (the contributor has not opted in). */
  contributor_name: string | null;
  is_current: boolean;
  verified_by: number | null;
  verified_at: string | null;
  disagreements?: Disagreement[];
  created: string | null;
  modified: string | null;
}

// ── Courses (backend api/courses.py, app/assignments.py) ───────────────────
// "Course", never "class": `class` is a DwC column on occurrences.
export interface Course {
  id: number; title: string; due_at: string | null; archived: boolean;
  created: string | null; owner_id: number;
  /** Only on the teacher's own copy. */
  invite_code?: string;
}
/** Counts per task state. `expired` = open but past its lock date (derived). */
export interface TaskProgress { open: number; expired: number; completed: number; returned: number }
export type TaskState = "open" | "expired" | "completed" | "returned";
export interface CourseTask {
  id: number; course_id: number; course_title: string | null; occurrence_id: string;
  assignee_id: number; status: "open" | "completed" | "returned"; state: TaskState;
  assigned_at: string | null; locked_until: string | null; completed_at: string | null;
  scientific_name: string | null; catalog_number: string | null; catalog_ref: string | null;
}
export interface CourseList {
  can_teach: boolean;
  owned: (Course & { n_members: number })[];
  joined: (Course & { goal: number; progress: TaskProgress | null })[];
}
export interface CourseMemberRow {
  user_id: number; name: string; orcid: string | null; goal: number;
  joined_at: string | null; progress: TaskProgress;
}
/** The teacher's view has `members`; a student's has `goal` + `progress`. */
export interface CourseDetail {
  course: Course; tasks: CourseTask[];
  members?: CourseMemberRow[];
  goal?: number; progress?: TaskProgress | null;
}
export interface AssignResult {
  assigned: number; locked_until: string;
  members: { user_id: number; given: number; short: number }[];
  /** On a shortfall: records in the filter skipped because NatureDB's own
   *  volunteers have them (completed or assigned there). */
  skipped_source?: number;
}
/** GET /api/occurrences/{id}/lock — names nobody. */
export interface RecordLock { locked: boolean; until: string | null; can_write: boolean }
