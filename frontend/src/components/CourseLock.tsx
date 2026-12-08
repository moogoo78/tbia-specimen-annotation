import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { t } from "../design/tokens";
import { Icon } from "../design/Icon";
import { api } from "../api/client";
import { useAuth } from "../auth";
import type { RecordLock } from "../api/types";

// A record assigned to a course is locked against new values from everyone but
// its student, the course's teacher and admins, until a date (backend
// app/assignments.py). The lock is read from its own uncached endpoint, never
// from the edge-cached record payload, and the answer names nobody: `can_write`
// is worked out from the session, so the student keeps their form.
//
// The server enforces the lock on every write; this only saves people from
// filling in a form that would be refused.

export const lockKey = (id: string) => ["record-lock", id];

export function useRecordLock(id: string): RecordLock | undefined {
  const { user } = useAuth();
  const q = useQuery({
    // The answer depends on who asks, so the user is part of the key.
    queryKey: [...lockKey(id), user?.id ?? null],
    queryFn: () => api.recordLock(id),
    staleTime: 30_000,
  });
  return q.data;
}

export function lockDate(iso: string | null): string {
  return iso ? iso.slice(0, 10) : "";
}

export function LockBanner({ lock }: { lock: RecordLock | undefined }) {
  const { t: tr } = useTranslation();
  if (!lock?.locked) return null;
  return (
    <div data-record-lock style={{
      display: "flex", alignItems: "flex-start", gap: 6, padding: "6px 8px",
      border: `1px solid ${t.border}`, background: t.panelAlt, fontSize: 11, lineHeight: 1.5,
    }}>
      <Icon name="alert" size={12} />
      <span>
        {tr("course.lockedUntil", { date: lockDate(lock.until) })}
        {" "}
        <span style={{ color: t.fgMuted }}>
          {lock.can_write ? tr("course.lockYouMay") : tr("course.lockOthersWait")}
        </span>
      </span>
    </div>
  );
}
