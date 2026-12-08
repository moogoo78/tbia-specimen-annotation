import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { t } from "../design/tokens";
import { api } from "../api/client";
import { useAuth } from "../auth";
import { Spinner, StatusPill } from "../components/ui";
import { ContributionList, Pager } from "../components/Contributions";
import { AdminSection, DefaultLicense, RankingOptIn } from "../components/ContributorSettings";
import { SHOW_LICENSE_UI } from "../licenses";
import { IdentificationCard } from "../components/IdentificationPanel";
import { TaskList } from "./Courses";

const PAGE = 50;
// Draft last: it is the one status that is not a contribution yet.
const STATUSES = ["posted", "draft", "withdrawn"];

// 個人貢獻 — everything about *your own* participation, and nothing about
// anyone else's.
//
// This page and /contributors are one decision made twice: what a person did is
// private-by-default and theirs to manage, what the platform did is public and
// belongs to everybody. The old /dashboard was both at once — your name opt-in
// and your default licence sat above a list of everyone's annotations and a
// table of every institution — so neither question had a page that answered it.
// The public half moved to /contributors; what is left here is yours.
//
// Two things separate it from its public twin at /contributors/:id: drafts are
// here, because they are private working state, and the counts are yours alone.
export function MyContributions() {
  const { t: tr } = useTranslation();
  const { user } = useAuth();
  const [status, setStatus] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);

  const page = useQuery({
    queryKey: ["my-annotations", status, offset],
    queryFn: () => api.myAnnotations({ status: status ?? undefined, limit: PAGE, offset }),
    enabled: !!user,
  });

  if (!user) {
    return (
      <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", color: t.fgMuted }}>
        <Link to="/login" style={{ color: t.accent }}>{tr("annotate.loginToAnnotate")} →</Link>
      </div>
    );
  }

  const summary = page.data?.summary ?? {};
  const items = page.data?.items ?? [];
  // A filter change must also reset the page, or picking "withdrawn" lands you
  // on the third page of a two-page list.
  const pick = (s: string | null) => { setStatus(s); setOffset(0); };

  const tab = (label: string, value: string | null, count: number | undefined) => {
    const on = status === value;
    return (
      <button key={value ?? "all"} onClick={() => pick(value)} style={{
        display: "flex", alignItems: "center", gap: 6, padding: "5px 10px",
        fontFamily: t.sans, cursor: "pointer",
        border: `1px solid ${on ? t.accent : t.border}`,
        background: on ? t.accentSoft : t.panel,
        color: on ? t.fg : t.fgMuted, fontWeight: on ? 600 : 400,
      }}>
        <span style={{ fontSize: 11 }}>{label}</span>
        <span style={{ fontSize: 13, fontFamily: t.mono, fontWeight: 600, color: t.fg }}>
          {(count ?? 0).toLocaleString()}
        </span>
      </button>
    );
  };

  return (
    <div style={{ flex: 1, overflow: "auto", padding: 16 }}>
      <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap" }}>
        <h2 style={{ fontSize: 18, fontWeight: 600, margin: 0 }}>{tr("mine.title")}</h2>
        <div style={{ flex: 1 }} />
        <Link to="/contributors" style={{ fontSize: 11, color: t.accent, textDecoration: "none" }}>
          {tr("mine.viewPublic")} →
        </Link>
      </div>
      <p style={{ fontSize: 11, color: t.fgMuted, margin: "6px 0 14px", maxWidth: 620, lineHeight: 1.6 }}>
        {tr("mine.blurb")}
      </p>

      <MyTasks />

      {/* The standing choices about how your work is published. They live with
          your work rather than in a settings page nobody opens. */}
      <RankingOptIn />
      {SHOW_LICENSE_UI && <DefaultLicense />}

      {/* Counts over everything of yours, not over this page. */}
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 10 }}>
        {tab(tr("mine.filterAll"), null, summary.total)}
        {STATUSES.filter((s) => summary[s]).map((s) => tab(tr(`status.${s}`), s, summary[s]))}
      </div>

      <div style={{ background: t.panel, border: `1px solid ${t.border}`, maxWidth: 720 }}>
        {page.isLoading ? <Spinner /> : (
          <ContributionList items={items} empty={tr("mine.empty")} />
        )}
        {!page.isLoading && items.length === 0 && status && (
          <div style={{ padding: "0 16px 12px", fontSize: 11, color: t.fgSubtle }}>
            <StatusPill status={status} />
          </div>
        )}
        <Pager total={page.data?.total ?? 0} limit={PAGE} offset={offset} onOffset={setOffset} />
      </div>

      <MyIdentifications userId={user.id} />

      {/* Neither personal nor public: a role's controls. Absent for everyone
          who does not hold the role. */}
      <div style={{ maxWidth: 720 }}>
        <AdminSection role={user.role} institution={user.institution_code} />
      </div>
    </div>
  );
}

// Your determinations (DwC Identification). They are submitted directly — there
// are no drafts — except rows saved as drafts before that rule, which are listed
// only here and still submit from their card.
function MyIdentifications({ userId }: { userId: number }) {
  const { t: tr } = useTranslation();
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ["myIdentifications"],
    queryFn: () => api.myIdentifications({ limit: 200 }),
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: Record<string, unknown> }) =>
      api.updateIdentification(id, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["myIdentifications"] }),
  });
  const items = list.data?.items ?? [];
  if (!list.isLoading && items.length === 0) return null;
  return (
    <div style={{ maxWidth: 720, marginTop: 18 }}>
      <h3 style={{ fontSize: 14, fontWeight: 600, margin: "0 0 8px" }}>
        {tr("ident.mine")} <span style={{ fontFamily: t.mono, fontWeight: 400, color: t.fgMuted }}>· {list.data?.total ?? 0}</span>
      </h3>
      {update.isError && (
        // e.g. a legacy draft submitted without nameAccordingTo: say why,
        // and where to fix it, rather than leaving the click to do nothing.
        <div style={{ padding: "6px 10px", marginBottom: 6, border: `1px solid ${t.danger}`, color: t.danger, fontSize: 11 }}>
          {tr("annotate.submitFailed")} — {(update.error as Error).message}
        </div>
      )}
      <div style={{ background: t.panel, border: `1px solid ${t.border}`, padding: "4px 12px" }}>
        {list.isLoading ? <Spinner /> : items.map((i) => (
          <div key={i.id}>
            <Link to={`/record/${encodeURIComponent(i.occurrence_id)}`}
              style={{ display: "block", fontSize: 10, fontFamily: t.mono, color: t.accent, textDecoration: "none", marginTop: 6 }}>
              {i.occurrence_id}{i.dataset_name ? ` · ${i.dataset_name}` : ""}
            </Link>
            <IdentificationCard i={i} userId={userId}
              onUpdate={(body) => update.mutate({ id: i.id, body })} />
          </div>
        ))}
      </div>
    </div>
  );
}

// Records assigned to you in a course, across courses. Absent for everyone
// who has never been assigned anything.
function MyTasks() {
  const { t: tr } = useTranslation();
  const q = useQuery({ queryKey: ["my-tasks"], queryFn: api.myTasks });
  const items = q.data?.items ?? [];
  // Open and expired first; finished work is on each course's page.
  const current = items.filter((x) => x.status === "open");
  if (q.isLoading || items.length === 0) return null;
  return (
    <div style={{ maxWidth: 720, marginBottom: 18 }}>
      <h3 style={{ fontSize: 14, fontWeight: 600, margin: "0 0 4px" }}>
        {tr("course.myTasks")} <span style={{ fontFamily: t.mono, fontWeight: 400, color: t.fgMuted }}>· {current.length}</span>
      </h3>
      <div style={{ fontSize: 11, color: t.fgMuted, marginBottom: 8 }}>
        {tr("course.myTasksBlurb")} <Link to="/courses" style={{ color: t.accent }}>{tr("nav.courses")} →</Link>
      </div>
      <TaskList tasks={current} showCourse />
    </div>
  );
}
