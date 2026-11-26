import { t, toneFor } from "../design/tokens";
import { Icon } from "../design/Icon";
import type { IconName } from "../design/Icon";
import { useTranslation } from "react-i18next";

export function GroupTag({ group }: { group?: string | null }) {
  if (!group) return <span style={{ color: t.fgSubtle }}>—</span>;
  return (
    <span style={{
      display: "inline-flex", alignItems: "center", gap: 4, fontSize: 10, fontWeight: 600,
      color: "#fff", background: toneFor(group), padding: "1px 5px", borderRadius: 2,
    }}>{group}</span>
  );
}

// `type_status` is not a yes/no column: 66 distinct values, and the two most
// common — 一般標本 (56k) and General (39k) — say the specimen is *not* a type.
// So do NotAType, Standard, 珍稀標本 and the 展示品 family, which are exhibition
// status rather than nomenclature. Rendering any of those as a type designation
// puts a red badge on ~99k ordinary records, which is why this is a shared
// predicate and not an `r.type_status &&` at each call site.
//
// It is a denylist, not a list of the type ranks: the ranks run long (Holotype,
// Paratype, Isosyntype, Paratopotype, 副選模標 …) and an unrecognised one is a
// real designation we should still show. The non-types are the short, stable end.
const NOT_A_TYPE = new Set(["general", "一般標本", "notatype", "standard", "珍稀標本"]);
const NOT_A_TYPE_PREFIX = ["一般展示品", "保育類展示品", "展示品"];

/** The type designation to display, or null when the value is not one.
 *  Multi-valued cells ("Holotype;Holotype", "Isotype;Type") are split, deduped
 *  and rejoined, since the raw string is what the provider packed. */
export function typeDesignation(value?: string | null): string | null {
  if (!value) return null;
  const parts = [...new Set(value.split(";").map((s) => s.trim()).filter(Boolean))]
    .filter((p) => !NOT_A_TYPE.has(p.toLowerCase())
      && !NOT_A_TYPE_PREFIX.some((prefix) => p.startsWith(prefix)));
  return parts.length ? parts.join(" · ") : null;
}

export function TypeTag({ value, filled }: { value?: string | null; filled?: boolean }) {
  const label = typeDesignation(value);
  if (!label) return null;
  return (
    <span style={{
      fontSize: 9, fontWeight: 700, fontFamily: t.mono, letterSpacing: 0.3,
      color: filled ? "#fff" : t.danger, background: filled ? t.danger : "transparent",
      padding: filled ? "1px 4px" : 0, borderRadius: filled ? 2 : 0,
    }}>{label.toUpperCase()}</span>
  );
}

/** What a contribution currently *is*, from the server's flags — never from a
 *  client-side vote count (backend app/consensus.py owns the rule). A posted
 *  row is verified, carries the community value, or is not the shown one. */
export type ContributionState = "draft" | "withdrawn" | "verified" | "consensus" | "other";

export function contributionState(row: {
  status: string; is_current?: boolean; verified_at?: string | null;
}): ContributionState {
  if (row.status === "draft") return "draft";
  if (row.status === "withdrawn") return "withdrawn";
  if (row.verified_at) return "verified";
  return row.is_current ? "consensus" : "other";
}

const STATE_TONE: Record<ContributionState, string> = {
  draft: t.fgMuted, withdrawn: t.fgSubtle, verified: t.ok, consensus: t.accent, other: t.fgMuted,
};

export function stateLabel(tr: (k: string) => string, s: ContributionState): string {
  return s === "draft" || s === "withdrawn" ? tr(`status.${s}`) : tr(`community.${s}`);
}

/** The state of one contribution. Pass the row; `status` alone is accepted for
 *  the few callers that only have a status (drafts, withdrawn). */
export function StatusPill({ status, row }: {
  status?: string;
  row?: { status: string; is_current?: boolean; verified_at?: string | null };
}) {
  const { t: tr } = useTranslation();
  // A bare status (a count tile) says nothing about whether the row is shown,
  // so it reads as the status itself — never as the "not adopted" state.
  const s = row ? contributionState(row) : null;
  const tone = s ? STATE_TONE[s] : status === "posted" ? t.accent : t.fgSubtle;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 4, fontSize: 10, color: t.fg }}>
      <span style={{ width: 6, height: 6, borderRadius: 3, background: tone }} />
      {s ? stateLabel(tr, s) : tr(`status.${status ?? "posted"}`)}
    </span>
  );
}

// Four dots: identification / coordinates / date / media.
export function CompletenessDots({ row, size = 7 }: {
  row: { has_identification: boolean; has_coordinates: boolean; has_date: boolean; has_media: boolean };
  size?: number;
}) {
  const flags: [boolean, string][] = [
    [row.has_identification, t.ok],
    [row.has_coordinates, t.accent],
    [row.has_date, t.warn],
    [row.has_media, "oklch(0.6 0.08 320)"],
  ];
  return (
    <span style={{ display: "inline-flex", gap: 3, alignItems: "center" }}>
      {flags.map(([on, c], i) => (
        <span key={i} title={["id", "geo", "date", "media"][i]} style={{
          width: size, height: size, borderRadius: 1,
          background: on ? c : "transparent",
          border: `1px solid ${on ? c : t.border}`,
        }} />
      ))}
    </span>
  );
}

export function Button({ children, onClick, primary, danger, small, disabled, title }: {
  children: React.ReactNode; onClick?: () => void; primary?: boolean; danger?: boolean;
  small?: boolean; disabled?: boolean; title?: string;
}) {
  return (
    <button onClick={onClick} disabled={disabled} title={title} style={{
      border: primary ? "none" : `1px solid ${t.border}`,
      background: disabled ? t.panelAlt : primary ? t.fg : t.panel,
      color: disabled ? t.fgSubtle : danger ? t.danger : primary ? t.bg : t.fg,
      padding: small ? "2px 8px" : "4px 12px", fontSize: small ? 11 : 12,
      fontFamily: t.sans, cursor: disabled ? "not-allowed" : "pointer", borderRadius: 2,
      fontWeight: primary ? 600 : 400, display: "inline-flex", alignItems: "center", gap: 5,
    }}>{children}</button>
  );
}

export function Spinner({ label }: { label?: string }) {
  return (
    <div style={{ padding: 24, color: t.fgSubtle, fontSize: 12, display: "flex", gap: 8, alignItems: "center" }}>
      <Icon name="cog" size={14} />{label || "Loading…"}
    </div>
  );
}

// Value provenance: ai (kept verbatim) · mixed (AI, then human-edited) ·
// manual (typed). Legacy rows may be blank → treated as manual (no tag).
export function SourceTag({ source, confidence }: { source: string; confidence?: number | null }) {
  const { t: tr } = useTranslation();
  if (source !== "ai" && source !== "mixed") return null;
  const tone = source === "ai" ? t.accent : t.warn;
  return (
    <span title={tr(`annotate.src_${source}`)} style={{
      display: "inline-flex", alignItems: "center", gap: 2, fontSize: 9,
      fontFamily: t.mono, color: tone, border: `1px solid ${tone}`, padding: "0 3px",
    }}>
      <Icon name="spark" size={8} />{tr(`annotate.src_${source}`)}
      {/* How sure the model was about the value now sitting in the widget —
          the one number that says which proposals to read twice. */}
      {confidence != null && <span title={tr("annotate.confidence")}>{Math.round(confidence * 100)}%</span>}
    </span>
  );
}

/** The record page's working panels (Fill the gaps, Identifications): quiet
 *  chrome on purpose. They sit beside the specimen, and the specimen's own data
 *  and image are what the eye should land on; a filled, coloured header bar
 *  per panel made the tools louder than the thing being worked on. */
export function WorkPanel({ title, icon, count, children, ...rest }: {
  /** Omit when something outside already names the panel (the record page's work tabs). */
  title?: string; icon?: IconName; count?: number; children: React.ReactNode;
} & React.HTMLAttributes<HTMLDivElement>) {
  return (
    <section {...rest} style={{ background: t.panel, border: `1px solid ${t.borderSoft}` }}>
      {title && <div style={{
        display: "flex", alignItems: "center", gap: 6, padding: "9px 14px 0",
        fontSize: 10, fontWeight: 600, letterSpacing: 0.5, textTransform: "uppercase", color: t.fgSubtle,
      }}>
        {icon && <Icon name={icon} size={11} />}
        {title}
        {count != null && count > 0 && <span style={{ fontFamily: t.mono, fontWeight: 400 }}>· {count}</span>}
      </div>}
      <div style={{ padding: title ? "8px 14px 14px" : 14, display: "flex", flexDirection: "column", gap: 10 }}>{children}</div>
    </section>
  );
}

/** Fields that flow into as many columns as the panel is wide. */
export const fieldGrid: React.CSSProperties = {
  display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(230px, 1fr))", columnGap: 14, rowGap: 8,
};

/** The catalog number as people cite it ("HAST:147549"), falling back to the
 *  provider's own value. The rule lives server-side (`search.CATALOG_REF_EXPR`);
 *  this only picks which field to print. */
export function catalogLabel(r: { catalog_ref?: string | null; catalog_number?: string | null }): string | null {
  return r.catalog_ref || r.catalog_number || null;
}
