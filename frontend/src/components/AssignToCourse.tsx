import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { t } from "../design/tokens";
import { Icon } from "../design/Icon";
import { api, filtersToParams } from "../api/client";
import { useAuth } from "../auth";
import { Button } from "./ui";
import type { AssignResult, Filters } from "../api/types";

// Explore's "assign these to a course", for teachers. The server re-runs the
// very filter on screen — Explore's query string *is* the API's, so this sends
// `filtersToParams` of the effective filters unchanged, never a hand-built
// query (frontend CLAUDE.md, *Explore's URL*). Each student is topped up to
// their goal, gaps first, from records no course has taken.
export function AssignToCourse({ filters, total }: { filters: Filters; total: number }) {
  const { t: tr } = useTranslation();
  const { user } = useAuth();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [courseId, setCourseId] = useState<number | null>(null);
  const [result, setResult] = useState<AssignResult | null>(null);
  const teaches = !!user && (user.is_teacher || user.role === "admin");
  const list = useQuery({ queryKey: ["courses"], queryFn: api.courses, enabled: teaches && open });
  const assign = useMutation({
    mutationFn: (id: number) => api.assignCourse(id, filtersToParams(filters).toString()),
    onSuccess: (r) => { setResult(r); qc.invalidateQueries({ queryKey: ["course"] }); qc.invalidateQueries({ queryKey: ["courses"] }); },
  });
  if (!teaches) return null;

  const courses = (list.data?.owned ?? []).filter((c) => !c.archived);
  const chosen = courseId ?? courses[0]?.id ?? null;
  const short = result ? result.members.reduce((n, m) => n + m.short, 0) : 0;

  return (
    <div style={{ position: "relative" }}>
      <button data-assign-course onClick={() => { setOpen((o) => !o); setResult(null); }}
        title={tr("course.assignTitle")} style={{
          display: "flex", alignItems: "center", gap: 5, height: 26, padding: "0 8px", cursor: "pointer",
          border: `1px solid ${open ? t.accent : t.border}`, background: open ? t.accentSoft : t.panel,
          color: open ? t.accent : t.fgMuted, fontSize: 11, fontFamily: t.sans,
        }}>
        <Icon name="user" size={12} />{tr("course.assignBtn")}
      </button>
      {open && (
        <div style={{
          position: "absolute", right: 0, top: 30, zIndex: 20, width: 300, padding: 12,
          background: t.panel, border: `1px solid ${t.border}`, boxShadow: "0 4px 14px rgba(0,0,0,0.12)",
          fontSize: 12, lineHeight: 1.5,
        }}>
          {list.isLoading ? tr("course.loading") : courses.length === 0 ? (
            <div>{tr("course.noneTaught")} <Link to="/courses" style={{ color: t.accent }}>{tr("course.create")} →</Link></div>
          ) : (
            <>
              <div style={{ color: t.fgMuted, fontSize: 11, marginBottom: 8 }}>
                {tr("course.assignExplain", { n: total.toLocaleString() })}
              </div>
              {/* Gaps first puts imageless records first (a missing image lowers
                  the completeness score), and a student cannot transcribe a
                  label nobody photographed. The server stays neutral; say so here. */}
              {!filters.has_media && (
                <div data-assign-no-media style={{ color: t.warn, fontSize: 11, marginBottom: 8 }}>
                  {tr("course.noMediaWarn")}
                </div>
              )}
              <select value={chosen ?? ""} onChange={(e) => setCourseId(Number(e.target.value))} style={{
                width: "100%", marginBottom: 8, border: `1px solid ${t.border}`, background: t.panelAlt,
                fontSize: 12, padding: "3px 4px", fontFamily: t.sans,
              }}>
                {courses.map((c) => <option key={c.id} value={c.id}>{c.title} ({tr("course.nMembers", { n: c.n_members })})</option>)}
              </select>
              <Button primary small disabled={!chosen || assign.isPending || total === 0}
                onClick={() => chosen && assign.mutate(chosen)}>{tr("course.assignGo")}</Button>
              {assign.isError && <div style={{ color: t.danger, fontSize: 11, marginTop: 6 }}>{(assign.error as Error).message}</div>}
              {result && (
                <div data-assign-result style={{ marginTop: 8, fontSize: 11 }}>
                  {tr("course.assignedN", { n: result.assigned, date: result.locked_until.slice(0, 10) })}
                  {short > 0 && <div style={{ color: t.fgMuted }}>{tr("course.shortN", { n: short })}</div>}
                  {short > 0 && (result.skipped_source ?? 0) > 0 && (
                    <div data-assign-skipped style={{ color: t.fgMuted }}>
                      {tr("course.skippedSourceN", { n: result.skipped_source })}
                    </div>
                  )}
                  {result.assigned === 0 && short === 0 && <div style={{ color: t.fgMuted }}>{tr("course.allAtGoal")}</div>}
                  <div><Link to={`/courses/${chosen}`} style={{ color: t.accent }}>{tr("course.openCourse")} →</Link></div>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
