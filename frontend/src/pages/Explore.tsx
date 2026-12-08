import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { t } from "../design/tokens";
import { Icon } from "../design/Icon";
import { api } from "../api/client";
import { NONE_VALUE, type Filters } from "../api/types";
import {
  emptyExplore, exploreParams, parseExplore, type ExploreState, type View,
} from "./exploreUrl";
import { FacetPanel } from "../components/FacetPanel";
import { taxonLabel } from "../components/TaxonSelect";
import type { CollectorRef } from "../components/CollectorSelect";
import { TableView, GridView, SplitList } from "../components/Results";
import { MapView } from "../components/MapView";
import { RecordDetailView } from "./RecordDetail";
import { Spinner } from "../components/ui";
import { AssignToCourse } from "../components/AssignToCourse";

type ArrayKey = "bio_group" | "kingdom_c" | "county" | "taxon_rank" | "basis_of_record" | "type_status" | "dataset_name";
type FlagKey = "missing_coordinates" | "missing_date" | "missing_identification" | "has_media";

const PAGE = 100;

export function Explore() {
  const { t: tr } = useTranslation();

  // The filter state lives in the URL, so a filtered view can be reloaded,
  // shared, and returned to with the back button. `parseExplore` reads it;
  // every setter below writes it back through `update`. Edits `replace` rather
  // than push, so the back button leaves the page instead of stepping through
  // every checkbox — while a record opened from here still returns to the
  // search that found it.
  const [sp, setSp] = useSearchParams();
  const state = useMemo(() => parseExplore(sp), [sp]);
  const { filters, sources, sort, offset, view } = state;

  // One write per handler, always. `setSearchParams` builds the next URL from
  // the render's `searchParams` — even given a function, it passes the closure
  // value, not a live ref — and `navigate` is async, so two calls in the same
  // handler both start from the pre-click URL and the second silently discards
  // the first. That is why the setters below fold in their own `offset: 0`
  // instead of leaving the caller to add a second call.
  const update = useCallback(
    (patch: (s: ExploreState) => Partial<ExploreState>) => {
      setSp(
        (prev) => {
          const cur = parseExplore(prev);
          return exploreParams({ ...cur, ...patch(cur) });
        },
        { replace: true },
      );
    },
    [setSp],
  );
  // Same signatures the component body already used, so only their backing
  // store changed: each of these now edits the URL.
  const setFilters = useCallback(
    (u: Filters | ((f: Filters) => Filters)) =>
      update((s) => ({ filters: typeof u === "function" ? u(s.filters) : u, offset: 0 })),
    [update],
  );
  const setSources = useCallback(
    (u: string[] | ((v: string[]) => string[])) =>
      update((s) => ({ sources: typeof u === "function" ? u(s.sources) : u, offset: 0 })),
    [update],
  );
  /** Paging only — every other edit resets the offset itself. */
  const setOffset = useCallback((n: number) => update(() => ({ offset: n })), [update]);
  const setSort = useCallback((v: string) => update(() => ({ sort: v, offset: 0 })), [update]);
  // The map fetches a different page size, so switching to it starts over.
  const setView = useCallback(
    (v: View) => update((s) => ({ view: v, offset: v === "map" ? 0 : s.offset })),
    [update],
  );

  const [qInput, setQInput] = useState(() => state.filters.q ?? "");
  const [showFacets, setShowFacets] = useState(true);
  // Split view: collapse the record list so the detail pane gets the full width.
  const [splitListOpen, setSplitListOpen] = useState(true);
  // Focusing a record (split view → annotate) gives it the whole width: the
  // list *and* the filter sidebar go. Leaving restores the sidebar to however
  // it was, so someone who had already closed the filters doesn't get them
  // forced back open. Every control that hides or shows the list goes through
  // these two, so the collapse arrows and the record's own button agree.
  const facetsBeforeFocus = useRef<boolean | null>(null);
  const focusRecord = () => {
    if (facetsBeforeFocus.current === null) facetsBeforeFocus.current = showFacets;
    setShowFacets(false);
    setSplitListOpen(false);
  };
  const unfocusRecord = () => {
    if (facetsBeforeFocus.current !== null) setShowFacets(facetsBeforeFocus.current);
    facetsBeforeFocus.current = null;
    setSplitListOpen(true);
  };
  const [activeId, setActiveId] = useState<string | undefined>();
  // Collector chips show names, but only ids are in the URL — a shared link
  // carries no labels — so they are resolved on arrival and remembered here.
  const [labels, setLabels] = useState<Record<number, string>>({});
  const collectors = useMemo<CollectorRef[]>(
    () => state.collectorIds.map((id) => ({ id, label: labels[id] ?? `#${id}` })),
    [state.collectorIds, labels],
  );

  const registry = useQuery({ queryKey: ["registry"], queryFn: () => api.registry(), staleTime: Infinity });

  // Expand selected child sources into their dataset ids; map collectors to ids.
  const effFilters = useMemo<Filters>(() => {
    const ids = new Set<string>();
    for (const key of sources) {
      const id = key.split("/")[1];
      if (id) ids.add(id);
    }
    return { ...filters, tbia_dataset_id: [...ids], collector_id: collectors.map((c) => c.id) };
  }, [filters, sources, collectors]);

  // Collector labels for the ids in the URL. A link into Explore used to hand
  // over {id,label} pairs through router state; the URL carries ids alone, so
  // the names the chips show are fetched once per id and cached.
  useEffect(() => {
    const missing = state.collectorIds.filter((id) => !(id in labels));
    if (!missing.length) return;
    let alive = true;
    Promise.all(missing.map((id) => api.collector(id).catch(() => null))).then((rs) => {
      if (!alive) return;
      const found: Record<number, string> = {};
      rs.forEach((c, i) => { found[missing[i]] = c?.label || `#${missing[i]}`; });
      setLabels((prev) => ({ ...prev, ...found }));
    });
    return () => { alive = false; };
  }, [state.collectorIds, labels]);

  // Keep the box in step when the URL changes from outside it — a link in, or
  // the back button.
  useEffect(() => { setQInput(filters.q ?? ""); }, [filters.q]);

  // Debounce the free-text box into the URL. The guard matters: without it the
  // initially empty box would write itself over a `q` that arrived in the link.
  useEffect(() => {
    if ((filters.q ?? "") === qInput) return;
    const h = setTimeout(() => {
      update((s) => ({ filters: { ...s.filters, q: qInput || undefined }, offset: 0 }));
    }, 350);
    return () => clearTimeout(h);
  }, [qInput, filters.q, update]);

  const order = sort === "scientific_name" || sort === "catalog_number" ? "asc" : "asc";
  // The map can only plot georeferenced records; without this the gaps-first
  // sort surfaces the least-complete rows (mostly missing coordinates) and the
  // map looks empty. A world bbox constrains the fetch to rows with lat/lon.
  const mapFilters = useMemo<Filters>(
    () => (effFilters.bbox ? effFilters : { ...effFilters, bbox: "-180,-90,180,90" }),
    [effFilters],
  );
  const search = useQuery({
    queryKey: ["search", view === "map" ? mapFilters : effFilters, sort, offset, view === "map"],
    queryFn: () => api.search(view === "map" ? mapFilters : effFilters, sort, order, view === "map" ? 500 : PAGE, offset),
    placeholderData: keepPreviousData,
  });
  const facets = useQuery({ queryKey: ["facets", effFilters], queryFn: () => api.facets(effFilters) });

  const toggle = (key: ArrayKey, value: string) => {
    setFilters((f) => {
      const cur = f[key];
      return { ...f, [key]: cur.includes(value) ? cur.filter((x) => x !== value) : [...cur, value] };
    });
  };
  const toggleFlag = (flag: FlagKey) => setFilters((f) => ({ ...f, [flag]: !f[flag] }));
  const toggleSource = (key: string) => {
    setSources((s) => {
      if (key.includes("/")) {  // child collection — toggle the one dataset
        return s.includes(key) ? s.filter((x) => x !== key) : [...s, key];
      }
      // parent institution "kind:code" — select all children, or clear them if all selected
      const [kind, code] = key.split(":") as ["institutions" | "aggregators", string];
      const ids = Object.keys(registry.data?.[kind]?.[code]?.datasets || {});
      const childKeys = ids.map((id) => `${key}/${id}`);
      const all = childKeys.length > 0 && childKeys.every((k) => s.includes(k));
      const rest = s.filter((k) => !childKeys.includes(k));
      return all ? rest : [...rest, ...childKeys];
    });
  };
  const setRecordRange = (from?: number, to?: number) =>
    setFilters((f) => ({ ...f, record_number_from: from, record_number_to: to }));
  const toggleTaxon = (key: string) =>
    setFilters((f) => ({
      ...f, taxon: f.taxon.includes(key) ? f.taxon.filter((x) => x !== key) : [...f.taxon, key],
    }));
  const setCatalog = (value?: string) =>
    setFilters((f) => ({ ...f, catalog: value }));
  const setRecordText = (value?: string) =>
    setFilters((f) => ({ ...f, record_number: value }));
  const toggleCollector = (c: CollectorRef) => {
    setLabels((l) => ({ ...l, [c.id]: c.label }));
    update((s) => ({
      collectorIds: s.collectorIds.includes(c.id)
        ? s.collectorIds.filter((x) => x !== c.id)
        : [...s.collectorIds, c.id],
      offset: 0,
    }));
  };
  const clear = () => {
    setQInput("");
    setSp(exploreParams(emptyExplore()), { replace: true });
  };

  const total = search.data?.total ?? 0;
  const rows = search.data?.items ?? [];

  // Clicking a row in any list view opens it in the split pane.
  const openRecord = (id: string) => { setActiveId(id); setView("split"); };
  // In split view, fall back to the first row when nothing is (or no longer) selected.
  const activeRowId = activeId && rows.some((r) => r.id === activeId) ? activeId : rows[0]?.id;

  const pager = (
    <div style={{ display: "flex", alignItems: "center", gap: 10, padding: "4px 10px", borderTop: `1px solid ${t.border}`, background: t.panelAlt, fontSize: 11 }}>
      <span style={{ color: t.fgMuted, fontFamily: t.mono }}>
        {total === 0 ? 0 : offset + 1}–{Math.min(offset + PAGE, total)} {tr("search.of")} {total.toLocaleString()}
      </span>
      <div style={{ flex: 1 }} />
      <button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))} style={pgBtn(offset === 0)}><Icon name="back" size={10} /></button>
      <button disabled={offset + PAGE >= total} onClick={() => setOffset(offset + PAGE)} style={pgBtn(offset + PAGE >= total)}><Icon name="caretR" size={10} /></button>
    </div>
  );

  const chips = useMemo(() => {
    const out: { label: string; onRemove: () => void }[] = [];
    if (filters.q) out.push({ label: `"${filters.q}"`, onRemove: () => setQInput("") });
    // group selected child sources by institution: collapse to one chip when fully selected.
    const byEntry = new Map<string, string[]>();
    sources.forEach((key) => {
      const entryKey = key.split("/")[0];  // "kind:code"
      byEntry.set(entryKey, [...(byEntry.get(entryKey) || []), key]);
    });
    byEntry.forEach((keys, entryKey) => {
      const [kind, code] = entryKey.split(":") as ["institutions" | "aggregators", string];
      const ent = registry.data?.[kind]?.[code];
      const ids = Object.keys(ent?.datasets || {});
      if (ent && keys.length === ids.length) {
        out.push({ label: ent.name, onRemove: () => toggleSource(entryKey) });
      } else {
        keys.forEach((k) => {
          const ds = ent?.datasets[k.split("/")[1]];
          out.push({ label: ds?.code || ds?.name || k, onRemove: () => toggleSource(k) });
        });
      }
    });
    collectors.forEach((c) => out.push({ label: c.label, onRemove: () => toggleCollector(c) }));
    if (filters.date_from || filters.date_to) {
      out.push({
        label: `${filters.date_from ?? ""} → ${filters.date_to ?? ""}`,
        onRemove: () => setFilters((f) => ({ ...f, date_from: undefined, date_to: undefined })),
      });
    }
    if (filters.year_from != null || filters.year_to != null) {
      out.push({
        label: `${filters.year_from ?? ""}–${filters.year_to ?? ""}`,
        onRemove: () => setFilters((f) => ({ ...f, year_from: undefined, year_to: undefined })),
      });
    }
    if (filters.record_number_from != null || filters.record_number_to != null) {
      out.push({
        label: `# ${filters.record_number_from ?? ""}–${filters.record_number_to ?? ""}`,
        onRemove: () => setRecordRange(undefined, undefined),
      });
    }
    filters.taxon.forEach((key) => {
      const { rank, name } = taxonLabel(key);
      out.push({ label: `${tr(`taxon.rank.${rank}`)} ${name}`, onRemove: () => toggleTaxon(key) });
    });
    if (filters.catalog) {
      out.push({ label: `${tr("facet.catalog")} ${filters.catalog}`, onRemove: () => setCatalog(undefined) });
    }
    if (filters.record_number) {
      out.push({ label: `# ${filters.record_number}`, onRemove: () => setRecordText(undefined) });
    }
    // Its own chip rather than a member of ArrayKey: scientific_name is an exact
    // filter with no facet behind it, so `toggle` has nothing to toggle against.
    filters.scientific_name.forEach((name) => out.push({
      label: name,
      onRemove: () => {
        setFilters((f) => ({ ...f, scientific_name: f.scientific_name.filter((x) => x !== name) }));
      },
    }));
    (["missing_identification", "missing_coordinates", "missing_date", "has_media"] as FlagKey[])
      .forEach((f) => filters[f] && out.push({ label: tr(`facet.${f}`), onRemove: () => toggleFlag(f) }));
    (["bio_group", "kingdom_c", "county", "taxon_rank", "basis_of_record", "type_status", "dataset_name"] as ArrayKey[])
      .forEach((k) => filters[k].forEach((v) => out.push({
        label: v === NONE_VALUE ? `${tr(`facet.${k}`)}: ${tr("facet.none")}` : v,
        onRemove: () => toggle(k, v),
      })));
    return out;
  }, [filters, sources, collectors, registry.data]);

  return (
    <div style={{ flex: 1, display: "flex", flexDirection: "column", minHeight: 0 }}>
      {/* query bar */}
      <div style={{ display: "flex", alignItems: "center", gap: 8, padding: "6px 10px", background: t.panel, borderBottom: `1px solid ${t.border}` }}>
        <button onClick={() => setShowFacets((s) => !s)} title={tr("search.filters")} style={{
          display: "flex", alignItems: "center", height: 26, padding: "0 7px", cursor: "pointer",
          border: `1px solid ${t.border}`,
          background: showFacets ? t.accentSoft : t.panel,
          color: showFacets ? t.accent : t.fgMuted,
        }}><Icon name="filter" size={13} /></button>
        <div style={{ position: "relative", flex: 1, maxWidth: 460 }}>
          <span style={{ position: "absolute", left: 8, top: 6, color: t.fgSubtle }}><Icon name="search" size={12} /></span>
          <input value={qInput} onChange={(e) => setQInput(e.target.value)} placeholder={tr("search.placeholder")} style={{
            width: "100%", boxSizing: "border-box", padding: "5px 6px 5px 26px", fontFamily: t.sans,
            fontSize: 12, border: `1px solid ${t.border}`, background: t.panelAlt, outline: "none",
          }} />
        </div>
        <div style={{ flex: 1 }} />
        <span style={{ fontFamily: t.mono, fontSize: 11, color: t.fgMuted }}>
          <b style={{ color: t.fg }}>{total.toLocaleString()}</b> {tr("search.results")}
        </span>
        <AssignToCourse filters={effFilters} total={total} />
        <div style={{ display: "flex", border: `1px solid ${t.border}` }}>
          {(["table", "grid", "split", "map"] as View[]).map((v) => (
            <button key={v} onClick={() => setView(v)} title={tr(`view.${v}`)} style={{
              padding: "0 8px", height: 26, border: "none",
              background: view === v ? t.accentSoft : "transparent",
              color: view === v ? t.accent : t.fgMuted, cursor: "pointer",
            }}><Icon name={v === "table" ? "rows" : v === "grid" ? "grid" : v === "split" ? "split" : "map"} size={13} /></button>
          ))}
        </div>
        <select value={sort} onChange={(e) => setSort(e.target.value)} style={{
          border: `1px solid ${t.border}`, background: t.panel, fontSize: 11, padding: "3px 4px", fontFamily: t.sans,
        }}>
          <option value="completeness_score">↑ {tr("col.completeness")}</option>
          <option value="standard_date">{tr("col.date")}</option>
          <option value="scientific_name">{tr("col.sciname")}</option>
          <option value="catalog_number">{tr("col.catalog")}</option>
        </select>
      </div>

      {/* active chips */}
      {chips.length > 0 && (
        <div style={{ display: "flex", flexWrap: "wrap", gap: 4, padding: "4px 8px", background: t.panelAlt, borderBottom: `1px solid ${t.borderSoft}`, alignItems: "center" }}>
          <span style={{ fontSize: 10, color: t.fgSubtle, fontFamily: t.mono, marginRight: 2 }}>WHERE</span>
          {chips.map((c, i) => (
            <span key={i} style={{ display: "inline-flex", alignItems: "center", gap: 4, padding: "1px 2px 1px 6px", background: t.panel, border: `1px solid ${t.border}`, fontSize: 11, maxWidth: 240 }}>
              <span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{c.label}</span>
              <button onClick={c.onRemove} style={{ border: "none", background: "none", padding: "2px 4px", cursor: "pointer", color: t.fgSubtle, display: "flex" }}><Icon name="x" size={9} /></button>
            </span>
          ))}
        </div>
      )}

      <div style={{ flex: 1, display: "flex", minHeight: 0 }}>
        {showFacets && (
          <FacetPanel facets={facets.data} filters={filters} onToggle={toggle} onToggleFlag={toggleFlag} onClear={clear}
            registry={registry.data} selectedSources={sources} onToggleSource={toggleSource}
            selectedCollectors={collectors} onToggleCollector={toggleCollector}
            onRecordRange={setRecordRange} onRecordText={setRecordText}
            onCatalog={setCatalog} onToggleTaxon={toggleTaxon} />
        )}

        {view === "split" ? (
          /* split-pane: dense list column + record detail (design variation B) */
          <>
            {splitListOpen ? (
              <div style={{ width: 380, flexShrink: 0, borderRight: `1px solid ${t.border}`, background: t.panel, display: "flex", flexDirection: "column", minHeight: 0 }}>
                <div style={{ display: "flex", alignItems: "center", padding: "3px 6px", borderBottom: `1px solid ${t.borderSoft}`, background: t.panelAlt }}>
                  <div style={{ flex: 1 }} />
                  <button onClick={focusRecord} title={tr("view.collapseList")} style={collapseBtn}>
                    <Icon name="back" size={12} />
                  </button>
                </div>
                {search.isLoading && !search.data
                  ? <Spinner />
                  : <SplitList rows={rows} activeId={activeRowId} onSelect={setActiveId} />}
                {pager}
              </div>
            ) : (
              <div style={{ width: 26, flexShrink: 0, borderRight: `1px solid ${t.border}`, background: t.panelAlt, display: "flex", justifyContent: "center", paddingTop: 4 }}>
                <button onClick={unfocusRecord} title={tr("view.expandList")} style={collapseBtn}>
                  <Icon name="caretR" size={12} />
                </button>
              </div>
            )}
            {activeRowId
              /* The list being open *is* preview mode: scanning rows, the pane
                 shows the record alone. Focusing hides the list and brings the
                 work column in; showing the list again goes back to preview. */
              ? <RecordDetailView key={activeRowId} id={activeRowId} embedded
                  preview={splitListOpen}
                  onFocus={focusRecord}
                  onUnfocus={unfocusRecord} />
              : <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", color: t.fgSubtle, fontSize: 12, background: t.panelAlt }}>{tr("search.results")}: 0</div>}
          </>
        ) : (
          <div style={{ flex: 1, display: "flex", flexDirection: "column", minWidth: 0 }}>
            {search.isLoading && !search.data ? <Spinner /> :
              view === "table" ? <TableView rows={rows} activeId={activeId} onSelect={openRecord} /> :
              view === "grid" ? <GridView rows={rows} activeId={activeId} onSelect={openRecord} /> :
              <MapView rows={rows} />}

            {view !== "map" && pager}
          </div>
        )}
      </div>
    </div>
  );
}

const pgBtn = (disabled: boolean): React.CSSProperties => ({
  border: `1px solid ${t.border}`, background: t.panel, padding: "2px 8px",
  cursor: disabled ? "not-allowed" : "pointer", color: disabled ? t.fgSubtle : t.fg, display: "flex",
});

const collapseBtn: React.CSSProperties = {
  border: "none", background: "transparent", cursor: "pointer",
  color: t.fgMuted, display: "flex", padding: 2,
};
