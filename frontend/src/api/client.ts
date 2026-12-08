import { emptyFilters, type Filters } from "./types";

const TOKEN_KEY = "tbia_token";

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}
export function setToken(token: string | null) {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { ...(options.headers as Record<string, string>) };
  const token = getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  if (options.body && !headers["Content-Type"]) headers["Content-Type"] = "application/json";

  // Signed in, skip the browser's HTTP cache. The server answers every
  // authenticated request `private, no-store` already, but a public read made
  // *before* signing in sits in that cache for `max-age` (keyed on the URL, not
  // the Authorization header), so a refetch right after posting, disagreeing
  // or verifying would be handed the earlier copy and the change would look lost.
  const cache: RequestCache | undefined = token ? "no-store" : options.cache;
  const res = await fetch(`/api${path}`, { ...options, headers, cache });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch { /* ignore */ }
    throw new ApiError(res.status, detail);
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export function filtersToParams(f: Filters): URLSearchParams {
  const p = new URLSearchParams();
  if (f.q) p.set("q", f.q);
  for (const key of ["bio_group", "kingdom_c", "county", "taxon_rank", "scientific_name",
    "basis_of_record", "type_status", "dataset_name", "tbia_dataset_id", "taxon"] as const) {
    for (const v of f[key]) p.append(key, v);
  }
  for (const id of f.collector_id) p.append("collector_id", String(id));
  for (const key of ["missing_coordinates", "missing_date",
    "missing_identification", "has_media"] as const) {
    if (f[key]) p.set(key, "true");
  }
  if (f.year_from != null) p.set("year_from", String(f.year_from));
  if (f.year_to != null) p.set("year_to", String(f.year_to));
  if (f.date_from) p.set("date_from", f.date_from);
  if (f.date_to) p.set("date_to", f.date_to);
  if (f.record_number_from != null) p.set("record_number_from", String(f.record_number_from));
  if (f.record_number_to != null) p.set("record_number_to", String(f.record_number_to));
  if (f.record_number) p.set("record_number", f.record_number);
  if (f.catalog) p.set("catalog", f.catalog);
  if (f.bbox) p.set("bbox", f.bbox);
  return p;
}

/** Inverse of `filtersToParams`, kept beside it so the two cannot drift.
 *
 *  The Explore page puts its filter state in the browser URL using these same
 *  names, which is why this lives here rather than in the page: `/explore?q=x`
 *  and `/api/occurrences?q=x` mean the same thing, and a page URL's query can be
 *  pasted onto the API to get exactly the rows the page is showing.
 *
 *  Absent boolean = false, matching both what `filtersToParams` writes and
 *  `emptyFilters()` — so a bare `/explore` parses to the landing defaults. */
export function paramsToFilters(p: URLSearchParams): Filters {
  const f = emptyFilters();
  f.q = p.get("q") || undefined;
  for (const key of ["bio_group", "kingdom_c", "county", "taxon_rank", "scientific_name",
    "basis_of_record", "type_status", "dataset_name", "tbia_dataset_id", "taxon"] as const) {
    f[key] = p.getAll(key);
  }
  f.collector_id = p.getAll("collector_id").map(Number).filter(Number.isFinite);
  for (const key of ["missing_coordinates", "missing_date",
    "missing_identification", "has_media"] as const) {
    f[key] = p.get(key) === "true";
  }
  const num = (k: string) => {
    const v = p.get(k);
    if (v == null || v === "") return undefined;
    const n = Number(v);
    return Number.isFinite(n) ? n : undefined;
  };
  f.year_from = num("year_from");
  f.year_to = num("year_to");
  f.date_from = p.get("date_from") || undefined;
  f.date_to = p.get("date_to") || undefined;
  f.record_number_from = num("record_number_from");
  f.record_number_to = num("record_number_to");
  f.record_number = p.get("record_number") || undefined;
  f.catalog = p.get("catalog") || undefined;
  f.bbox = p.get("bbox") || undefined;
  return f;
}

/** Shared query string for the paged contribution routes — an absent status
 *  means "every status the route is willing to show", never `status=`. */
function pageParams(p: { status?: string; limit?: number; offset?: number }): string {
  const qs = new URLSearchParams();
  if (p.status) qs.set("status", p.status);
  if (p.limit != null) qs.set("limit", String(p.limit));
  if (p.offset) qs.set("offset", String(p.offset));
  return qs.toString();
}

export const api = {
  // ORCID-only sign-in. `orcidConfig` returns the public params for building the
  // authorize URL; `orcidCallback` exchanges the returned code for our JWT.
  orcidConfig: () =>
    request<{ authorize_endpoint: string; client_id: string; redirect_uri: string; scope: string }>(
      "/auth/orcid/config"),
  orcidCallback: (code: string) =>
    request<{ access_token: string; user: import("./types").User }>("/auth/orcid/callback", {
      method: "POST", body: JSON.stringify({ code }),
    }),
  me: () => request<import("./types").User>("/auth/me"),
  // `public_display_name: ""` clears the chosen name back to the ORCID one.
  updateMe: (patch: { show_in_ranking?: boolean; public_display_name?: string; default_license?: string }) =>
    request<import("./types").User>("/auth/me", { method: "PATCH", body: JSON.stringify(patch) }),

  // Public — no token needed.
  /** One collector. Explore uses it to put names on the chips for the ids in
   *  its URL, which a shared link carries without labels. */
  collector: (id: number) =>
    request<import("./types").Collector>(`/collectors/${id}`),
  collectorCareer: (id: number) =>
    request<import("./types").Career>(`/collectors/${id}/career`),

  samplingEvents: (p: { q?: string; year_from?: number; year_to?: number; collector_id?: number } = {}) => {
    const qs = new URLSearchParams();
    if (p.q?.trim()) qs.set("q", p.q.trim());
    if (p.year_from != null) qs.set("year_from", String(p.year_from));
    if (p.year_to != null) qs.set("year_to", String(p.year_to));
    if (p.collector_id != null) qs.set("collector_id", String(p.collector_id));
    const s = qs.toString();
    return request<import("./types").SamplingEvent[]>(`/sampling-events${s ? `?${s}` : ""}`);
  },

  // Records each event's collectors hold within its years, keyed by event id
  // (as a string — it comes off JSON). A count, not an association.
  samplingEventCounts: () =>
    request<Record<string, number>>("/sampling-events/counts"),

  stories: () => request<import("./types").StoryIndexEntry[]>("/stories"),
  story: (key: string) => request<import("./types").Story>(`/stories/${key}`),

  volunteers: (range: import("./types").VolunteerRange = "all", limit = 20) =>
    request<{ range: string; items: import("./types").Volunteer[] }>(
      `/volunteers?range=${range}&limit=${limit}`),

  // Dev-only sign-in (backend NDB_DEV_LOGIN). config.enabled is false in prod.
  devLoginConfig: () =>
    request<import("./types").DevLoginConfig>("/auth/dev-login/config"),
  devLogin: (email: string) =>
    request<{ access_token: string; user: import("./types").User }>("/auth/dev-login", {
      method: "POST", body: JSON.stringify({ email }),
    }),

  search: (f: Filters, sort: string, order: string, limit: number, offset: number) => {
    const p = filtersToParams(f);
    p.set("sort", sort); p.set("order", order);
    p.set("limit", String(limit)); p.set("offset", String(offset));
    return request<import("./types").SearchResult>(`/occurrences?${p}`);
  },
  /** Per-reference hit counts for a pasted catalog list (search.py's `catalog_matches`). */
  catalogMatches: (catalog: string) =>
    request<{ ref: string; n: number }[]>(
      `/occurrences/catalog-matches?${new URLSearchParams({ catalog })}`),
  facets: (f: Filters) =>
    request<import("./types").FacetResult>(`/occurrences/facets?${filtersToParams(f)}`),
  /** A random draw from the rows matching `f`. Uncached on the server by
   *  design, so every call — every "draw three others" — is a fresh sample. */
  queue: (f: Filters, limit = 3) => {
    const p = filtersToParams(f);
    p.set("limit", String(limit));
    return request<import("./types").QueueResult>(`/occurrences/queue?${p}`);
  },
  detail: (id: string) => request<import("./types").OccurrenceDetail>(`/occurrences/${id}`),
  datasets: (limit = 200) => request<import("./types").Dataset[]>(`/datasets?limit=${limit}`),
  registry: () => request<import("./types").Registry>(`/registry`),

  // The per-institution annotation report — public, never drafts. A record's
  // own detail (images + history) is `detail()`, not a report endpoint.
  reportIndex: () =>
    request<{ items: import("./types").ReportIndexRow[] }>(`/reports/institutions`),
  institutionReport: (code: string) =>
    request<import("./types").InstitutionReport>(`/reports/institutions/${encodeURIComponent(code)}`),
  reportRecords: (code: string, f: import("./types").ReportFilters, limit = 50, offset = 0) => {
    const p = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    for (const k of ["state", "field", "tbia_dataset_id"] as const) if (f[k]) p.set(k, f[k]!);
    return request<{ total: number; items: import("./types").ReportRecord[]; limit: number; offset: number }>(
      `/reports/institutions/${encodeURIComponent(code)}/records?${p}`);
  },

  // The taxonomic index — one row per distinct scientific_name in the store.
  species: (opts: {
    q?: string; scope?: import("./types").SpeciesScope;
    sort?: import("./types").SpeciesSort; order?: "asc" | "desc";
    limit?: number; offset?: number;
  } = {}) => {
    const p = new URLSearchParams({
      scope: opts.scope ?? "species",
      sort: opts.sort ?? "records",
      order: opts.order ?? "desc",
      limit: String(opts.limit ?? 50),
      offset: String(opts.offset ?? 0),
    });
    if (opts.q) p.set("q", opts.q);
    return request<import("./types").SpeciesList>(`/species?${p}`);
  },

  taxonChildren: (key?: string) =>
    request<{ items: import("./types").TaxonNode[]; n_unplaced: number }>(
      `/taxa/children${key ? `?${new URLSearchParams({ key })}` : ""}`),
  taxonSearch: (q: string, limit = 20) =>
    request<import("./types").TaxonNode[]>(
      `/taxa/search?${new URLSearchParams({ q, limit: String(limit) })}`),
  collectors: (q = "", limit = 25) => {
    const p = new URLSearchParams({ limit: String(limit) });
    if (q) p.set("q", q);
    return request<import("./types").Collector[]>(`/collectors?${p}`);
  },
  // The browsable index. `nonce` only exists to give a reshuffle a fresh URL.
  collectorBoard: (opts: {
    q?: string; sort?: import("./types").CollectorSort;
    minRecords?: number; limit?: number; offset?: number; nonce?: number;
  } = {}) => {
    const p = new URLSearchParams({
      sort: opts.sort ?? "records",
      min_records: String(opts.minRecords ?? 10),
      limit: String(opts.limit ?? 50),
      offset: String(opts.offset ?? 0),
    });
    if (opts.q) p.set("q", opts.q);
    if (opts.nonce) p.set("nonce", String(opts.nonce));
    return request<import("./types").CollectorBoard>(`/collectors/board?${p}`);
  },
  resolveCollector: (recordedBy: string) =>
    request<import("./types").Collector | null>(
      `/collectors/resolve?recorded_by=${encodeURIComponent(recordedBy)}`),

  extract: (id: string) =>
    request<import("./types").ExtractResponse>(`/occurrences/${id}/extract`, { method: "POST" }),
  extractPrompt: (id: string) =>
    request<import("./types").ExtractPromptResponse>(`/occurrences/${id}/extract-prompt`),
  extractPaste: (id: string, raw: string) =>
    request<import("./types").ExtractResponse>(`/occurrences/${id}/extract-paste`, {
      method: "POST", body: JSON.stringify({ raw }),
    }),
  // Admin-only: users and their identifier flag (backend api/users.py).
  adminUsers: (p: { q?: string; identifiers?: boolean; role?: string; sort?: string; limit?: number; offset?: number } = {}) => {
    const qs = new URLSearchParams();
    if (p.q) qs.set("q", p.q);
    if (p.identifiers) qs.set("identifiers", "true");
    if (p.role) qs.set("role", p.role);
    if (p.sort) qs.set("sort", p.sort);
    if (p.limit) qs.set("limit", String(p.limit));
    if (p.offset) qs.set("offset", String(p.offset));
    return request<{ total: number; items: import("./types").AdminUser[] }>(`/admin/users?${qs}`);
  },
  adminUser: (id: number) => request<import("./types").AdminUserDetail>(`/admin/users/${id}`),
  /** Role, institution (a registry code; "" clears it), identifier flag. */
  updateAdminUser: (id: number, body: import("./types").AdminUserPatch) =>
    request<import("./types").AdminUser>(`/admin/users/${id}`, {
      method: "PATCH", body: JSON.stringify(body),
    }),
  transcribeConfig: () =>
    request<import("./types").TranscribeConfig>("/transcribe/config"),
  // Admin-only: move the route for everyone (403 otherwise).
  setTranscribeConfig: (route: import("./types").TranscribeRoute) =>
    request<import("./types").TranscribeConfig>("/transcribe/config", {
      method: "PUT", body: JSON.stringify({ route }),
    }),
  scheduleTranscribe: (id: string, opts?: import("./types").TranscribeOptions) =>
    request<import("./types").TranscribeRequest>(`/occurrences/${id}/transcribe-request`, {
      method: "POST",
      body: opts ? JSON.stringify(opts) : undefined,
    }),
  // Admin only: run the transcription in the request instead of queueing it.
  // Holds the connection for the tens of seconds a vision call takes, and a
  // pipeline failure comes back as status "failed" rather than an HTTP error.
  transcribeNow: (id: string, opts?: import("./types").TranscribeOptions) =>
    request<import("./types").TranscribeRequest>(`/occurrences/${id}/transcribe-now`, {
      method: "POST",
      body: opts ? JSON.stringify(opts) : undefined,
    }),
  createAnnotation: (id: string, body: Record<string, unknown>) =>
    request<import("./types").Annotation>(`/occurrences/${id}/annotations`, {
      method: "POST", body: JSON.stringify(body),
    }),
  updateAnnotation: (annId: number, body: Record<string, unknown>) =>
    request<import("./types").Annotation>(`/annotations/${annId}`, {
      method: "PATCH", body: JSON.stringify(body),
    }),
  /** Disagree (or, with `undo`, retract) / verify (curators, own institution). */
  disagree: (kind: ContributionKind, id: number, comment?: string, undo = false) =>
    request<unknown>(`/${kind}s/${id}/disagree`, undo ? { method: "DELETE" } : {
      method: "POST", body: JSON.stringify({ comment: comment || null }),
    }),
  verify: (kind: ContributionKind, id: number, undo = false) =>
    request<unknown>(`/${kind}s/${id}/verify`, { method: undo ? "DELETE" : "POST" }),
  taicolSuggest: (q: string, lang: "zh-hant" | "en-us") =>
    request<import("./types").TaicolSuggestion[]>(
      `/taicol/suggest?${new URLSearchParams({ q, lang })}`),
  taicolTree: (parent?: string) =>
    request<import("./types").TaicolNode[]>(`/taicol/tree${parent ? `?parent=${encodeURIComponent(parent)}` : ""}`),
  taicolRelease: () => request<import("./types").TaicolRelease | null>(`/taicol/release`),
  taicolTaxon: (taxonId: string) =>
    request<import("./types").TaicolTaxon>(`/taicol/taxon/${encodeURIComponent(taxonId)}`),
  createIdentification: (id: string, body: Record<string, unknown>) =>
    request<import("./types").Identification>(`/occurrences/${id}/identifications`, {
      method: "POST", body: JSON.stringify(body),
    }),
  updateIdentification: (identId: number, body: Record<string, unknown>) =>
    request<import("./types").Identification>(`/identifications/${identId}`, {
      method: "PATCH", body: JSON.stringify(body),
    }),
  myIdentifications: (p: { status?: string; limit?: number; offset?: number } = {}) =>
    request<{ total: number; items: import("./types").Identification[] }>(
      `/identifications?mine=true&${pageParams(p)}`),
  // Items carry their specimen (`Contribution`, not `Annotation`) so the
  // dashboard can group by the record rather than list fields with no subject.
  listAnnotations: (params: Record<string, string>) =>
    request<import("./types").ContributionPage &
            { summary: import("./types").ContributionSummary }>(
      `/annotations?${new URLSearchParams(params)}`),

  // A contributor's work as a place. The first two are public — they are what a
  // record byline and a ranking row open into — and never include drafts; the
  // third is the signed-in contributor's own view, drafts and real totals
  // included. Separate routes rather than one with a "me": only the public pair
  // is edge-cacheable.
  /** The platform's public activity: everyone's contributions, never drafts. */
  contributions: (p: { status?: string; limit?: number; offset?: number } = {}) =>
    request<import("./types").ContributionPage &
            { summary: import("./types").ContributionSummary }>(`/contributions?${pageParams(p)}`),
  contributor: (id: number) =>
    request<import("./types").ContributorProfile>(`/contributors/${id}`),
  contributorAnnotations: (id: number, p: { status?: string; limit?: number; offset?: number } = {}) =>
    request<import("./types").ContributionPage>(`/contributors/${id}/annotations?${pageParams(p)}`),
  myAnnotations: (p: { status?: string; limit?: number; offset?: number } = {}) =>
    request<import("./types").ContributionPage & { summary: import("./types").ContributionSummary }>(
      `/annotations/mine?${pageParams(p)}`),
  // Courses (backend api/courses.py). All per-user, never publicly cached.
  courses: () => request<import("./types").CourseList>("/courses"),
  course: (id: number) => request<import("./types").CourseDetail>(`/courses/${id}`),
  createCourse: (body: { title: string; due_at?: string | null }) =>
    request<import("./types").Course>("/courses", { method: "POST", body: JSON.stringify(body) }),
  updateCourse: (id: number, body: { title?: string; due_at?: string | null; clear_due?: boolean; archived?: boolean }) =>
    request<import("./types").Course>(`/courses/${id}`, { method: "PATCH", body: JSON.stringify(body) }),
  regenerateInviteCode: (id: number) =>
    request<import("./types").Course>(`/courses/${id}/invite-code`, { method: "POST" }),
  joinCourse: (code: string) =>
    request<import("./types").Course>("/courses/join", { method: "POST", body: JSON.stringify({ code }) }),
  setMemberGoal: (id: number, userId: number, goal: number) =>
    request<{ user_id: number; goal: number }>(`/courses/${id}/members/${userId}`, {
      method: "PATCH", body: JSON.stringify({ goal }),
    }),
  removeMember: (id: number, userId: number) =>
    request<{ removed: number; returned: number }>(`/courses/${id}/members/${userId}`, { method: "DELETE" }),
  /** `query` is Explore's own query string, sent unchanged (`filtersToParams`). */
  assignCourse: (id: number, query: string, memberIds?: number[]) =>
    request<import("./types").AssignResult>(`/courses/${id}/assign?${query}`, {
      method: "POST", body: JSON.stringify(memberIds ? { member_ids: memberIds } : {}),
    }),
  myTasks: () => request<{ items: import("./types").CourseTask[] }>("/me/tasks"),
  returnTask: (taskId: number) =>
    request<import("./types").CourseTask>(`/tasks/${taskId}/return`, { method: "POST" }),
  updateTask: (taskId: number, body: { assignee_id?: number; locked_until?: string; release?: boolean }) =>
    request<import("./types").CourseTask>(`/tasks/${taskId}`, { method: "PATCH", body: JSON.stringify(body) }),
  recordLock: (id: string) => request<import("./types").RecordLock>(`/occurrences/${id}/lock`),
  exportProvider: (datasetName: string, basis: "all" | "verified" = "all") =>
    request<{ dataset_name: string; count: number; deltas: Record<string, unknown>[] }>(
      `/export/provider?dataset_name=${encodeURIComponent(datasetName)}&basis=${basis}&format=json`),
};

/** The two tables a disagreement or verification can point at. */
export type ContributionKind = "annotation" | "identification";
