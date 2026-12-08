import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { t } from "../design/tokens";
import { api } from "../api/client";
import { useAuth } from "../auth";
import { Button, Spinner, catalogLabel } from "../components/ui";
import { lockDate } from "../components/CourseLock";
import type { CourseDetail, CourseTask, TaskProgress, TaskState } from "../api/types";
import { exploreUrl } from "./exploreUrl";

// 課程 — a teacher assigns students records with goals; each assignment locks
// its record against everyone else until a date (backend app/assignments.py).
// "Course" in code because `class` is a DwC column; the UI may say 班級.
//
// Three screens: /courses (yours, taught and joined, plus joining by code),
// /courses/:id (the teacher's management view, or a student's own tasks), and
// /join/:code (the consent sentence, then join).

const page: React.CSSProperties = { flex: 1, overflow: "auto", padding: 16 };
const box: React.CSSProperties = { background: t.panel, border: `1px solid ${t.border}`, maxWidth: 820 };
const input: React.CSSProperties = {
  border: `1px solid ${t.border}`, background: t.panelAlt, padding: "4px 6px",
  fontSize: 12, fontFamily: t.sans, outline: "none",
};
const th: React.CSSProperties = {
  textAlign: "left", fontSize: 10, color: t.fgSubtle, fontWeight: 500, padding: "6px 8px",
  borderBottom: `1px solid ${t.border}`, textTransform: "uppercase", letterSpacing: 0.3,
};
const td: React.CSSProperties = { padding: "6px 8px", borderBottom: `1px solid ${t.borderSoft}`, fontSize: 12 };

function NeedLogin() {
  const { t: tr } = useTranslation();
  return (
    <div style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", color: t.fgMuted }}>
      <Link to="/login" style={{ color: t.accent }}>{tr("course.loginFirst")} →</Link>
    </div>
  );
}

function ErrorLine({ error }: { error: unknown }) {
  if (!error) return null;
  return <div style={{ fontSize: 11, color: t.danger, marginTop: 6 }}>{(error as Error).message}</div>;
}

export function ProgressLine({ goal, p }: { goal: number; p: TaskProgress | null | undefined }) {
  const { t: tr } = useTranslation();
  const done = p?.completed ?? 0;
  const pct = goal > 0 ? Math.min(100, Math.round((done / goal) * 100)) : 0;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 11 }}>
      <span style={{ width: 80, height: 6, background: t.panelAlt, border: `1px solid ${t.border}`, position: "relative" }}>
        <span style={{ position: "absolute", left: 0, top: 0, bottom: 0, width: `${pct}%`, background: t.accent }} />
      </span>
      <span style={{ fontFamily: t.mono }}>{done}/{goal}</span>
      <span style={{ color: t.fgSubtle }}>
        {tr("course.nOpen", { n: p?.open ?? 0 })}{p?.expired ? ` · ${tr("course.nExpired", { n: p.expired })}` : ""}
      </span>
    </span>
  );
}

export function StateTag({ state }: { state: TaskState }) {
  const { t: tr } = useTranslation();
  const color = state === "completed" ? t.accent : state === "expired" ? t.danger : state === "returned" ? t.fgSubtle : t.fg;
  return <span style={{ fontSize: 10, fontFamily: t.mono, color, textTransform: "uppercase" }}>{tr(`course.state.${state}`)}</span>;
}

function RecordLink({ task }: { task: CourseTask }) {
  return (
    <Link to={`/record/${encodeURIComponent(task.occurrence_id)}`} style={{ color: t.accent, textDecoration: "none" }}>
      {task.scientific_name || catalogLabel(task) || task.occurrence_id}
    </Link>
  );
}

// ── /courses ───────────────────────────────────────────────────────────────

export function Courses() {
  const { t: tr } = useTranslation();
  const { user } = useAuth();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [title, setTitle] = useState("");
  const [due, setDue] = useState("");
  const [code, setCode] = useState("");

  const list = useQuery({ queryKey: ["courses"], queryFn: api.courses, enabled: !!user });
  const create = useMutation({
    mutationFn: () => api.createCourse({ title, due_at: due ? `${due}T23:59:59Z` : null }),
    onSuccess: (c) => { qc.invalidateQueries({ queryKey: ["courses"] }); nav(`/courses/${c.id}`); },
  });

  if (!user) return <NeedLogin />;
  const d = list.data;

  return (
    <div style={page}>
      <h2 style={{ fontSize: 18, fontWeight: 600, margin: 0 }}>{tr("course.title")}</h2>
      <p style={{ fontSize: 11, color: t.fgMuted, margin: "6px 0 14px", maxWidth: 620, lineHeight: 1.6 }}>
        {tr("course.blurb")}
      </p>

      <div style={{ ...box, padding: 12, marginBottom: 14 }}>
        <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>{tr("course.joinTitle")}</div>
        <div style={{ display: "flex", gap: 6 }}>
          <input value={code} onChange={(e) => setCode(e.target.value.toUpperCase())}
            placeholder={tr("course.codePlaceholder")} style={{ ...input, fontFamily: t.mono, width: 160 }} />
          <Button small disabled={!code.trim()} onClick={() => nav(`/join/${encodeURIComponent(code.trim())}`)}>
            {tr("course.join")}
          </Button>
        </div>
      </div>

      {list.isLoading && <Spinner />}

      {d && d.joined.length > 0 && (
        <>
          <h3 style={{ fontSize: 14, fontWeight: 600, margin: "0 0 8px" }}>{tr("course.joined")}</h3>
          <div style={{ ...box, marginBottom: 14 }}>
            {d.joined.map((c) => (
              <div key={c.id} style={{ display: "flex", alignItems: "center", gap: 10, padding: "8px 12px", borderBottom: `1px solid ${t.borderSoft}` }}>
                <Link to={`/courses/${c.id}`} style={{ color: t.accent, textDecoration: "none", fontSize: 13, flex: 1 }}>{c.title}</Link>
                {c.archived && <span style={{ fontSize: 10, color: t.fgSubtle }}>{tr("course.archived")}</span>}
                <ProgressLine goal={c.goal} p={c.progress} />
              </div>
            ))}
          </div>
        </>
      )}

      {d?.can_teach && (
        <>
          <h3 style={{ fontSize: 14, fontWeight: 600, margin: "0 0 8px" }}>{tr("course.teaching")}</h3>
          <div style={{ ...box, marginBottom: 10 }}>
            {d.owned.length === 0 && <div style={{ padding: 12, fontSize: 11, color: t.fgSubtle }}>{tr("course.noneTaught")}</div>}
            {d.owned.map((c) => (
              <div key={c.id} style={{ display: "flex", alignItems: "center", gap: 10, padding: "8px 12px", borderBottom: `1px solid ${t.borderSoft}` }}>
                <Link to={`/courses/${c.id}`} style={{ color: t.accent, textDecoration: "none", fontSize: 13, flex: 1 }}>{c.title}</Link>
                {c.archived && <span style={{ fontSize: 10, color: t.fgSubtle }}>{tr("course.archived")}</span>}
                <span style={{ fontSize: 11, color: t.fgMuted }}>{tr("course.nMembers", { n: c.n_members })}</span>
                {c.due_at && <span style={{ fontSize: 11, color: t.fgMuted, fontFamily: t.mono }}>{tr("course.due")} {lockDate(c.due_at)}</span>}
              </div>
            ))}
          </div>
          <div style={{ ...box, padding: 12 }}>
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>{tr("course.create")}</div>
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
              <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder={tr("course.titlePlaceholder")}
                style={{ ...input, flex: "1 1 220px" }} />
              <label style={{ fontSize: 11, color: t.fgMuted, display: "inline-flex", gap: 4, alignItems: "center" }}>
                {tr("course.due")}
                <input type="date" value={due} onChange={(e) => setDue(e.target.value)} style={input} />
              </label>
              <Button primary small disabled={!title.trim() || create.isPending} onClick={() => create.mutate()}>
                {tr("course.createBtn")}
              </Button>
            </div>
            <div style={{ fontSize: 10, color: t.fgSubtle, marginTop: 6 }}>{tr("course.dueHint")}</div>
            <ErrorLine error={create.error} />
          </div>
        </>
      )}
    </div>
  );
}

// ── /join/:code ────────────────────────────────────────────────────────────

export function JoinCourse() {
  const { t: tr } = useTranslation();
  const { user } = useAuth();
  const { code = "" } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const join = useMutation({
    mutationFn: () => api.joinCourse(code),
    onSuccess: (c) => { qc.invalidateQueries({ queryKey: ["courses"] }); nav(`/courses/${c.id}`); },
  });
  if (!user) return <NeedLogin />;
  return (
    <div style={page}>
      <div style={{ ...box, padding: 16, maxWidth: 520 }}>
        <h2 style={{ fontSize: 16, fontWeight: 600, margin: "0 0 8px" }}>{tr("course.joinTitle")}</h2>
        <div style={{ fontFamily: t.mono, fontSize: 14, marginBottom: 10 }}>{code}</div>
        {/* Joining is the student's consent to the teacher seeing their name
            and progress (backend api/courses.py, *Names*). Say so first. */}
        <p style={{ fontSize: 12, lineHeight: 1.6, color: t.fgMuted, margin: "0 0 12px" }}>{tr("course.consent")}</p>
        <Button primary disabled={join.isPending} onClick={() => join.mutate()}>{tr("course.joinBtn")}</Button>
        <ErrorLine error={join.error} />
      </div>
    </div>
  );
}

// ── /courses/:id ───────────────────────────────────────────────────────────

export function CourseView() {
  const { user } = useAuth();
  const { id = "" } = useParams();
  const cid = Number(id);
  const q = useQuery({ queryKey: ["course", cid], queryFn: () => api.course(cid), enabled: !!user && !!cid });
  if (!user) return <NeedLogin />;
  if (q.isLoading) return <div style={page}><Spinner /></div>;
  if (q.isError || !q.data) return <div style={page}><ErrorLine error={q.error} /></div>;
  return q.data.members ? <TeacherView d={q.data} /> : <StudentView d={q.data} />;
}

function StudentView({ d }: { d: CourseDetail }) {
  const { t: tr } = useTranslation();
  return (
    <div style={page}>
      <Link to="/courses" style={{ fontSize: 11, color: t.accent, textDecoration: "none" }}>← {tr("course.title")}</Link>
      <h2 style={{ fontSize: 18, fontWeight: 600, margin: "6px 0 4px" }}>{d.course.title}</h2>
      <div style={{ marginBottom: 12 }}><ProgressLine goal={d.goal ?? 0} p={d.progress} /></div>
      <TaskList tasks={d.tasks} />
    </div>
  );
}

/** A student's tasks — on their course page and, across courses, on /me. */
export function TaskList({ tasks, showCourse }: { tasks: CourseTask[]; showCourse?: boolean }) {
  const { t: tr } = useTranslation();
  const qc = useQueryClient();
  const give = useMutation({
    mutationFn: (taskId: number) => api.returnTask(taskId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["course"] });
      qc.invalidateQueries({ queryKey: ["my-tasks"] });
      qc.invalidateQueries({ queryKey: ["courses"] });
    },
  });
  if (tasks.length === 0) return <div style={{ ...box, padding: 12, fontSize: 11, color: t.fgSubtle }}>{tr("course.noTasks")}</div>;
  return (
    <div style={box}>
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead><tr>
          <th style={th}>{tr("course.colRecord")}</th>
          {showCourse && <th style={th}>{tr("course.colCourse")}</th>}
          <th style={th}>{tr("course.colState")}</th>
          <th style={th}>{tr("course.colLockedUntil")}</th>
          <th style={th} />
        </tr></thead>
        <tbody>
          {tasks.map((task) => (
            <tr key={task.id} data-task={task.id}>
              <td style={td}><RecordLink task={task} /></td>
              {showCourse && <td style={td}><Link to={`/courses/${task.course_id}`} style={{ color: t.fgMuted }}>{task.course_title}</Link></td>}
              <td style={td}><StateTag state={task.state} /></td>
              <td style={{ ...td, fontFamily: t.mono, fontSize: 11 }}>{task.status === "open" ? lockDate(task.locked_until) : "—"}</td>
              <td style={{ ...td, textAlign: "right" }}>
                {task.status === "open" && (
                  <Button small disabled={give.isPending} onClick={() => give.mutate(task.id)}
                    title={tr("course.giveBackHint")}>{tr("course.giveBack")}</Button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <ErrorLine error={give.error} />
    </div>
  );
}

function TeacherView({ d }: { d: CourseDetail }) {
  const { t: tr } = useTranslation();
  const qc = useQueryClient();
  const c = d.course;
  const members = d.members ?? [];
  const names = new Map(members.map((m) => [m.user_id, m.name]));
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["course", c.id] });
    qc.invalidateQueries({ queryKey: ["courses"] });
  };
  const goal = useMutation({ mutationFn: (v: { uid: number; goal: number }) => api.setMemberGoal(c.id, v.uid, v.goal), onSuccess: refresh });
  const remove = useMutation({ mutationFn: (uid: number) => api.removeMember(c.id, uid), onSuccess: refresh });
  const regen = useMutation({ mutationFn: () => api.regenerateInviteCode(c.id), onSuccess: refresh });
  const archive = useMutation({ mutationFn: (archived: boolean) => api.updateCourse(c.id, { archived }), onSuccess: refresh });
  const task = useMutation({
    mutationFn: (v: { id: number; body: { assignee_id?: number; locked_until?: string; release?: boolean } }) =>
      api.updateTask(v.id, v.body),
    onSuccess: refresh,
  });
  const [stateFilter, setStateFilter] = useState<TaskState | "">("open");
  const shown = d.tasks.filter((x) => !stateFilter || x.state === stateFilter);
  const joinLink = c.invite_code ? `${window.location.origin}/join/${c.invite_code}` : "";
  const plusWeek = (iso: string | null) => {
    const base = iso ? new Date(iso) : new Date();
    return new Date(Math.max(base.getTime(), Date.now()) + 7 * 86_400_000).toISOString();
  };

  return (
    <div style={page}>
      <Link to="/courses" style={{ fontSize: 11, color: t.accent, textDecoration: "none" }}>← {tr("course.title")}</Link>
      <div style={{ display: "flex", alignItems: "baseline", gap: 10, flexWrap: "wrap", margin: "6px 0 10px" }}>
        <h2 style={{ fontSize: 18, fontWeight: 600, margin: 0 }}>{c.title}</h2>
        {c.due_at && <span style={{ fontSize: 11, color: t.fgMuted, fontFamily: t.mono }}>{tr("course.due")} {lockDate(c.due_at)}</span>}
        {c.archived && <span style={{ fontSize: 11, color: t.fgSubtle }}>{tr("course.archived")}</span>}
        <div style={{ flex: 1 }} />
        <Button small danger={!c.archived} disabled={archive.isPending}
          title={c.archived ? undefined : tr("course.archiveHint")}
          onClick={() => archive.mutate(!c.archived)}>
          {c.archived ? tr("course.unarchive") : tr("course.archive")}
        </Button>
      </div>

      {/* Inviting */}
      <div style={{ ...box, padding: 12, marginBottom: 12 }}>
        <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <span style={{ fontSize: 11, color: t.fgMuted }}>{tr("course.inviteCode")}</span>
          <span data-invite-code style={{ fontFamily: t.mono, fontSize: 16, letterSpacing: 1 }}>{c.invite_code}</span>
          <input readOnly value={joinLink} onFocus={(e) => e.target.select()}
            style={{ ...input, flex: "1 1 260px", fontFamily: t.mono, fontSize: 11 }} />
          <Button small disabled={regen.isPending} title={tr("course.regenHint")} onClick={() => regen.mutate()}>
            {tr("course.regen")}
          </Button>
        </div>
      </div>

      {/* Assigning happens from Explore, where the filter is built. */}
      <div style={{ ...box, padding: 12, marginBottom: 12, fontSize: 12, lineHeight: 1.6 }}>
        {tr("course.assignHow")}{" "}
        <Link to={exploreUrl({ flags: { has_media: true } })} style={{ color: t.accent }}>{tr("course.openExplore")} →</Link>
      </div>

      {/* Members */}
      <h3 style={{ fontSize: 14, fontWeight: 600, margin: "0 0 8px" }}>
        {tr("course.members")} <span style={{ fontFamily: t.mono, fontWeight: 400, color: t.fgMuted }}>· {members.length}</span>
      </h3>
      <div style={{ fontSize: 10, color: t.fgSubtle, margin: "-4px 0 6px" }}>{tr("course.namesNote")}</div>
      <div style={{ ...box, marginBottom: 14 }}>
        {members.length === 0 ? <div style={{ padding: 12, fontSize: 11, color: t.fgSubtle }}>{tr("course.noMembers")}</div> : (
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead><tr>
              <th style={th}>{tr("course.colStudent")}</th>
              <th style={th}>{tr("course.colGoal")}</th>
              <th style={th}>{tr("course.colProgress")}</th>
              <th style={th} />
            </tr></thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.user_id} data-member={m.user_id}>
                  <td style={td}>
                    {m.name}
                    {m.orcid && <a href={`https://orcid.org/${m.orcid}`} target="_blank" rel="noreferrer noopener"
                      style={{ marginLeft: 6, fontSize: 10, fontFamily: t.mono, color: t.fgSubtle }}>{m.orcid}</a>}
                  </td>
                  <td style={td}>
                    <input type="number" min={0} max={200} defaultValue={m.goal} key={`${m.user_id}-${m.goal}`}
                      data-goal={m.user_id}
                      onBlur={(e) => {
                        const v = Number(e.target.value);
                        if (Number.isFinite(v) && v !== m.goal) goal.mutate({ uid: m.user_id, goal: v });
                      }}
                      style={{ ...input, width: 64, fontFamily: t.mono }} />
                  </td>
                  <td style={td}><ProgressLine goal={m.goal} p={m.progress} /></td>
                  <td style={{ ...td, textAlign: "right" }}>
                    <Button small danger disabled={remove.isPending} title={tr("course.removeHint")}
                      onClick={() => remove.mutate(m.user_id)}>{tr("course.remove")}</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <ErrorLine error={goal.error || remove.error} />
      </div>

      {/* Tasks */}
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
        <h3 style={{ fontSize: 14, fontWeight: 600, margin: 0 }}>{tr("course.tasks")}</h3>
        <select value={stateFilter} onChange={(e) => setStateFilter(e.target.value as TaskState | "")} style={{ ...input, fontSize: 11 }}>
          <option value="">{tr("course.allStates")}</option>
          {(["open", "expired", "completed", "returned"] as TaskState[]).map((s) => (
            <option key={s} value={s}>{tr(`course.state.${s}`)} ({d.tasks.filter((x) => x.state === s).length})</option>
          ))}
        </select>
      </div>
      <div style={box}>
        {shown.length === 0 ? <div style={{ padding: 12, fontSize: 11, color: t.fgSubtle }}>{tr("course.noTasks")}</div> : (
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead><tr>
              <th style={th}>{tr("course.colRecord")}</th>
              <th style={th}>{tr("course.colStudent")}</th>
              <th style={th}>{tr("course.colState")}</th>
              <th style={th}>{tr("course.colLockedUntil")}</th>
              <th style={th} />
            </tr></thead>
            <tbody>
              {shown.map((x) => (
                <tr key={x.id} data-task={x.id}>
                  <td style={td}><RecordLink task={x} /></td>
                  <td style={td}>
                    {x.status === "open" ? (
                      <select value={x.assignee_id} disabled={task.isPending}
                        onChange={(e) => task.mutate({ id: x.id, body: { assignee_id: Number(e.target.value) } })}
                        style={{ ...input, fontSize: 11 }}>
                        {!names.has(x.assignee_id) && <option value={x.assignee_id}>#{x.assignee_id}</option>}
                        {members.map((m) => <option key={m.user_id} value={m.user_id}>{m.name}</option>)}
                      </select>
                    ) : (names.get(x.assignee_id) ?? `#${x.assignee_id}`)}
                  </td>
                  <td style={td}><StateTag state={x.state} /></td>
                  <td style={{ ...td, fontFamily: t.mono, fontSize: 11 }}>{x.status === "open" ? lockDate(x.locked_until) : "—"}</td>
                  <td style={{ ...td, textAlign: "right", whiteSpace: "nowrap" }}>
                    {x.status === "open" && <>
                      <Button small disabled={task.isPending} title={tr("course.extendHint")}
                        onClick={() => task.mutate({ id: x.id, body: { locked_until: plusWeek(x.locked_until) } })}>
                        {tr("course.extend")}
                      </Button>{" "}
                      <Button small disabled={task.isPending} title={tr("course.releaseHint")}
                        onClick={() => task.mutate({ id: x.id, body: { release: true } })}>
                        {tr("course.release")}
                      </Button>
                    </>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <ErrorLine error={task.error} />
      </div>
    </div>
  );
}
