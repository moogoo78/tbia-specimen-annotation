// The community model on a record (backend app/consensus.py): nobody reviews a
// post. A field shows its verified value, else the community's; anyone signed
// in may agree (post the same value) or disagree; the author may withdraw; the
// record's own institution curator may verify.
//
// Nothing here decides a field's value. The server ships `is_current` per row
// and a `FieldState` per field, and this only renders them — a client-side
// tally would be a second definition of the rule, and the two would drift.
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { t } from "../design/tokens";
import { api, type ContributionKind } from "../api/client";
import { useAuth } from "../auth";
import type { Disagreement, FieldState, OccurrenceDetail } from "../api/types";
import { contributorLabel } from "../contributors";
import { Button } from "./ui";

/** Whether the signed-in user may verify on this record — a hint for the UI
 *  only; the server checks again (curation.can_verify). */
export function useCanVerify(record: OccurrenceDetail | undefined): boolean {
  const { user } = useAuth();
  const curator = user?.role === "curator" && !!user.institution_code;
  const reg = useQuery({ queryKey: ["registry"], queryFn: api.registry, staleTime: 3_600_000, enabled: curator });
  if (!user || !record) return false;
  if (user.role === "admin") return true;
  if (!curator || !reg.data) return false;
  const src = reg.data.institutions[user.institution_code!] ?? reg.data.aggregators[user.institution_code!];
  const ds = record.tbia_dataset_id as string | null;
  return !!src && !!ds && ds in src.datasets;
}

const BASIS_TONE: Record<FieldState["basis"], string> = {
  verified: t.ok, consensus: t.accent, disputed: t.warn,
};

/** How a field's shown value was reached: verified / community value / disputed. */
export function FieldStateBadge({ state }: { state?: FieldState | null }) {
  const { t: tr } = useTranslation();
  if (!state) return null;
  const hint = state.basis === "consensus"
    ? tr("community.consensusHint", { votes: state.votes, against: state.disagree })
    : tr(`community.${state.basis}Hint`);
  return (
    <span data-field-state={state.basis} title={hint} style={{
      display: "inline-flex", alignItems: "center", gap: 4, fontSize: 10, color: t.fg, whiteSpace: "nowrap",
    }}>
      <span style={{ width: 6, height: 6, borderRadius: 3, background: BASIS_TONE[state.basis] }} />
      {tr(`community.${state.basis}`)}
      {state.basis === "consensus" && state.votes > 1 && (
        <span style={{ color: t.fgSubtle, fontFamily: t.mono }}>×{state.votes}</span>
      )}
    </span>
  );
}

/** Who disagrees with a row, named under the same opt-in rule as a byline. */
export function DisagreementList({ items, userId }: { items?: Disagreement[]; userId?: number }) {
  const { t: tr } = useTranslation();
  if (!items || items.length === 0) return null;
  return (
    <div data-disagreements style={{ fontSize: 10, color: t.warn, marginTop: 2 }}>
      {tr("community.disagreedBy")}{" "}
      {items.map((d, i) => (
        <span key={d.user_id}>
          {i > 0 && ", "}
          {d.user_id === userId ? tr("community.you") : contributorLabel(tr, d.user_name, d.user_id)}
          {d.comment && <span style={{ color: t.fgMuted }}> — “{d.comment}”</span>}
        </span>
      ))}
    </div>
  );
}

type Row = {
  id: number; status: string; contributor_id: number;
  verified_at: string | null; disagreements?: Disagreement[];
};

/** The actions on one posted row. `onAgree` posts the same value under the
 *  signed-in user's name (the caller knows how to rebuild the value);
 *  omitted, there is no Agree button. */
export function CommunityActions({ kind, row, occurrenceId, canVerify, canDisagree = true, onAgree }: {
  kind: ContributionKind;
  row: Row;
  occurrenceId: string;
  canVerify: boolean;
  /** Identifications take the identifier flag to disagree, as to post. */
  canDisagree?: boolean;
  onAgree?: () => Promise<unknown>;
}) {
  const { t: tr } = useTranslation();
  const { user } = useAuth();
  const qc = useQueryClient();
  const [asking, setAsking] = useState(false);
  const [why, setWhy] = useState("");
  const [after, setAfter] = useState(false);
  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["detail", occurrenceId] });
    qc.invalidateQueries({ queryKey: ["myIdentifications"] });
  };
  const act = useMutation({
    mutationFn: (fn: () => Promise<unknown>) => fn(),
    onSuccess: refresh,
  });

  if (!user || row.status !== "posted") return null;
  const mine = row.contributor_id === user.id;
  const iDisagree = !!row.disagreements?.some((d) => d.user_id === user.id);
  const busy = act.isPending;

  return (
    <span data-community-actions={row.id} style={{ display: "inline-flex", flexWrap: "wrap", gap: 4, marginLeft: "auto", alignItems: "center" }}>
      {!mine && onAgree && !iDisagree && (
        <Button small disabled={busy} title={tr("community.agreeHint")} onClick={() => act.mutate(onAgree)}>
          {tr("community.agree")}
        </Button>
      )}
      {!mine && canDisagree && (iDisagree ? (
        <Button small disabled={busy} onClick={() => act.mutate(() => api.disagree(kind, row.id, undefined, true))}>
          {tr("community.undisagree")}
        </Button>
      ) : asking ? (
        <span style={{ display: "inline-flex", gap: 4, alignItems: "center" }}>
          <input data-disagree-why value={why} onChange={(e) => setWhy(e.target.value)} placeholder={tr("community.disagreeWhy")}
            style={{ fontSize: 11, padding: "2px 5px", border: `1px solid ${t.border}`, width: 160 }} />
          <Button small danger disabled={busy} onClick={() => act.mutate(async () => {
            await api.disagree(kind, row.id, why.trim() || undefined);
            setAsking(false); setWhy(""); setAfter(true);
          })}>{tr("community.disagreeSend")}</Button>
          <Button small onClick={() => setAsking(false)}>×</Button>
        </span>
      ) : (
        <Button small danger disabled={busy} title={tr("community.disagreeHint")} onClick={() => setAsking(true)}>
          {tr("community.disagree")}
        </Button>
      ))}
      {mine && (
        <Button small disabled={busy} title={tr("community.withdrawHint")}
          onClick={() => act.mutate(() => kind === "annotation"
            ? api.updateAnnotation(row.id, { status: "withdrawn" })
            : api.updateIdentification(row.id, { status: "withdrawn" }))}>
          {tr("community.withdraw")}
        </Button>
      )}
      {canVerify && (row.verified_at ? (
        <Button small disabled={busy} onClick={() => act.mutate(() => api.verify(kind, row.id, true))}>
          {tr("community.unverify")}
        </Button>
      ) : (
        <Button small primary disabled={busy} title={tr("community.verifyHint")}
          onClick={() => act.mutate(() => api.verify(kind, row.id))}>
          {tr("community.verify")}
        </Button>
      ))}
      {after && <span style={{ fontSize: 10, color: t.fgMuted, flexBasis: "100%" }}>{tr("community.disagreeThen")}</span>}
      {act.isError && <span style={{ fontSize: 10, color: t.danger, flexBasis: "100%" }}>{(act.error as Error).message}</span>}
    </span>
  );
}
