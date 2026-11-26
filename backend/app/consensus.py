"""The community value of a field: who posted what, who disagrees, who verified.

Nobody reviews a post. A field's shown value — on the record page, in the
provider export, in the ranking — is decided here, by one rule, iNaturalist's:

1. Each contributor counts once: their **latest posted** row on the field.
2. Rows are grouped by value (whitespace-collapsed, case-folded; for an
   identification the TaiCOL name id when there is one, else the name), so
   "agreeing" is posting the same value — a vote is a person, not a click.
3. A value scores supporters − people who disagree with it.
4. A **verified** row (a curator's or an admin's) wins outright. Otherwise the
   highest score above zero wins, ties going to the newest. No positive score
   is **disputed**: the record keeps showing the provider's own value.

The result is stored, not recomputed per read: `is_current` is true on every
row carrying the shown value, and `recompute()` runs after anything that can
move it (a post, a withdrawal, a disagreement, a verification). Every reader is
then a plain `WHERE is_current`. It touches the handful of rows on one field.

`decide()` is pure, so the record detail (which needs the vote tally, not just
the flag) and `recompute()` cannot disagree about the rule.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import delete, distinct, select
from sqlalchemy.orm import Session

from .models import Annotation, Disagreement, Identification, User, public_name

# An identification has no field: the determination *is* the thing voted on.
IDENT_FIELD = "identification"
MODELS = {"annotation": Annotation, "identification": Identification}
# Rows a field's history is made of; drafts are private and never part of it.
VISIBLE = ("posted", "withdrawn")


def _norm(v: str | None) -> str:
    return re.sub(r"\s+", " ", (v or "").strip()).casefold()


def value_key(kind: str, row: Any) -> str:
    """What two rows must share to count as the same value."""
    if kind == "annotation":
        return _norm(row.proposed_value)
    return row.scientific_name_id or _norm(row.scientific_name)


def field_of(kind: str, row: Any) -> str:
    return row.field if kind == "annotation" else IDENT_FIELD


def _ts(dt: datetime | None) -> datetime:
    """Comparable time: SQLite hands back naive UTC, a row created in this
    session still holds the aware value it was built with."""
    if dt is None:
        return datetime.min
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def _order(r: Any) -> tuple[datetime, int]:
    return (_ts(r.created), r.id or 0)


def _model(kind: str):
    try:
        return MODELS[kind]
    except KeyError:
        raise ValueError(f"unknown kind {kind!r}") from None


def _field_rows(db: Session, kind: str, occ_id: str, field: str) -> list[Any]:
    M = _model(kind)
    q = select(M).where(M.occurrence_id == occ_id, M.status.in_(VISIBLE))
    if kind == "annotation":
        q = q.where(M.field == field)
    return list(db.execute(q.order_by(M.created, M.id)).scalars().all())


def disagreers_by_target(db: Session, kind: str, ids: list[int]) -> dict[int, set[int]]:
    out: dict[int, set[int]] = defaultdict(set)
    if ids:
        for target, uid in db.execute(
            select(Disagreement.target_id, Disagreement.user_id)
            .where(Disagreement.kind == kind, Disagreement.target_id.in_(ids))
        ).all():
            out[target].add(uid)
    return out


def decide(kind: str, rows: list[Any], disagree: dict[int, set[int]]) -> dict[str, Any]:
    """The rule, over one field's rows (any order) and who disagrees with each.

    Returns `basis` (verified | consensus | disputed | None when nothing is
    posted), `shown_id` (the row whose value the record shows), `current_ids`
    (every row carrying that value from someone who still holds it), and a
    per-value `tally` for display."""
    posted = sorted((r for r in rows if r.status == "posted"), key=_order)
    latest: dict[int, Any] = {}
    for r in posted:
        latest[r.contributor_id] = r  # later rows overwrite: one vote per person

    groups: dict[str, list[Any]] = defaultdict(list)
    for r in latest.values():
        groups[value_key(kind, r)].append(r)

    def against(key: str) -> set[int]:
        users: set[int] = set()
        for r in posted:
            if value_key(kind, r) == key:
                users |= disagree.get(r.id, set())
        return users - {r.contributor_id for r in groups.get(key, [])}

    # A value only disagreed with (its poster has since moved on) still scores,
    # negatively — it is not a candidate, but the tally should say so.
    keys = set(groups) | {value_key(kind, r) for r in posted if disagree.get(r.id)}
    tally = {}
    for key in keys:
        g = groups.get(key, [])
        newest = max(g, key=_order) if g else None
        tally[key] = {"votes": len(g), "disagree": len(against(key)), "newest": newest}

    verified = [r for r in posted if r.verified_at is not None]
    shown = None
    if verified:
        shown = max(verified, key=lambda r: (_ts(r.verified_at), r.id or 0))
        basis = "verified"
    else:
        cands = [(t["votes"] - t["disagree"], *_order(t["newest"]), k)
                 for k, t in tally.items() if t["newest"] is not None]
        best = max(cands) if cands else None
        if best and best[0] > 0:
            shown = tally[best[3]]["newest"]
            basis = "consensus"
        else:
            basis = "disputed" if posted else None

    current: set[int] = set()
    if shown is not None:
        key = value_key(kind, shown)
        current = {r.id for r in groups.get(key, [])} | {shown.id}
    return {
        "basis": basis,
        "shown_id": shown.id if shown else None,
        "current_ids": current,
        "tally": tally,
    }


def recompute(db: Session, kind: str, occ_id: str, field: str) -> dict[str, Any]:
    """Re-derive `is_current` for one field. The caller commits."""
    rows = _field_rows(db, kind, occ_id, field)
    result = decide(kind, rows, disagreers_by_target(db, kind, [r.id for r in rows]))
    for r in rows:
        r.is_current = r.id in result["current_ids"]
    return result


def recompute_row(db: Session, kind: str, row: Any) -> dict[str, Any]:
    db.flush()
    return recompute(db, kind, row.occurrence_id, field_of(kind, row))


def recompute_all(db: Session) -> int:
    """Every field that has a visible row. The migration's last step."""
    n = 0
    for occ, field in db.execute(
        select(distinct(Annotation.occurrence_id), Annotation.field)
        .where(Annotation.status.in_(VISIBLE))
    ).all():
        recompute(db, "annotation", occ, field)
        n += 1
    for (occ,) in db.execute(
        select(distinct(Identification.occurrence_id)).where(Identification.status.in_(VISIBLE))
    ).all():
        recompute(db, "identification", occ, IDENT_FIELD)
        n += 1
    return n


# ── what a record page needs beside the rows ────────────────────────────────

def disagreements_for(db: Session, kind: str, ids: list[int]) -> dict[int, list[dict[str, Any]]]:
    """Who disagrees with each row, named under the same opt-in rule as a byline."""
    out: dict[int, list[dict[str, Any]]] = defaultdict(list)
    if not ids:
        return out
    for d, u in db.execute(
        select(Disagreement, User).join(User, Disagreement.user_id == User.id)
        .where(Disagreement.kind == kind, Disagreement.target_id.in_(ids))
        .order_by(Disagreement.created)
    ).all():
        out[d.target_id].append({
            "user_id": d.user_id,
            "user_name": public_name(u),
            "comment": d.comment,
            "created": d.created.isoformat() if d.created else None,
        })
    return out


def field_states(kind: str, rows: list[Any], disagree: dict[int, set[int]]) -> dict[str, dict[str, Any]]:
    """Per field: how its shown value was reached, for the record page's badge."""
    by_field: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        by_field[field_of(kind, r)].append(r)
    out = {}
    for field, rs in by_field.items():
        d = decide(kind, rs, disagree)
        if d["basis"] is None:
            continue
        shown = next((r for r in rs if r.id == d["shown_id"]), None)
        t = d["tally"].get(value_key(kind, shown)) if shown else None
        out[field] = {
            "basis": d["basis"],
            "shown_id": d["shown_id"],
            "votes": t["votes"] if t else 0,
            "disagree": t["disagree"] if t else 0,
            # How many distinct values people currently hold for the field.
            "n_values": sum(1 for x in d["tally"].values() if x["votes"]),
        }
    return out


# ── actions (raise the HTTP error the routes return; the caller commits) ────

def _require_posted(row: Any) -> None:
    if row.status != "posted":
        raise HTTPException(status_code=400, detail="Only a posted value can be acted on")


def disagree(db: Session, kind: str, row: Any, user: User, comment: str | None) -> None:
    _require_posted(row)
    if row.contributor_id == user.id:
        raise HTTPException(status_code=400, detail="Withdraw your own post instead of disagreeing with it")
    comment = (comment or "").strip()[:2000] or None
    d = db.execute(
        select(Disagreement).where(Disagreement.kind == kind, Disagreement.target_id == row.id,
                                   Disagreement.user_id == user.id)
    ).scalar_one_or_none()
    if d is None:
        db.add(Disagreement(kind=kind, target_id=row.id, user_id=user.id, comment=comment))
    else:
        d.comment = comment
    recompute_row(db, kind, row)


def undisagree(db: Session, kind: str, row: Any, user: User) -> None:
    db.execute(delete(Disagreement).where(Disagreement.kind == kind, Disagreement.target_id == row.id,
                                          Disagreement.user_id == user.id))
    recompute_row(db, kind, row)


def verify(db: Session, kind: str, row: Any, user: User) -> None:
    """One verified row per field: verifying this one un-verifies the others."""
    _require_posted(row)
    for r in _field_rows(db, kind, row.occurrence_id, field_of(kind, row)):
        if r.id != row.id and r.verified_at is not None:
            r.verified_by = r.verified_at = None
    row.verified_by = user.id
    row.verified_at = datetime.now(timezone.utc)
    recompute_row(db, kind, row)


def unverify(db: Session, kind: str, row: Any) -> None:
    row.verified_by = row.verified_at = None
    recompute_row(db, kind, row)


# ── the one-time move off the review queue ──────────────────────────────────

def migrate_review_queue(engine) -> dict[str, int] | None:
    """Rewrite review-queue rows into the community model, in place, once.

    submitted → posted; accepted / merged → posted + verified by whoever
    reviewed it; rejected → posted + a disagreement by the reviewer (or
    withdrawn, when the reviewer was its own author); role reviewer → curator.
    Then derive `is_current` everywhere. Idempotent: a second run finds no old
    status and returns None.
    """
    from sqlalchemy.orm import Session as _S

    old = ("submitted", "accepted", "rejected", "merged")
    marks = ",".join("?" * len(old))
    counts: dict[str, int] = {}
    with engine.begin() as conn:
        n_users = conn.exec_driver_sql("UPDATE users SET role='curator' WHERE role='reviewer'").rowcount
        pending = sum(
            conn.exec_driver_sql(f"SELECT count(*) FROM {t} WHERE status IN ({marks})", old).fetchone()[0]
            for t in ("annotations", "identifications")
        )
        if not pending and not n_users:
            return None
        counts["reviewers_to_curators"] = n_users
        for table, kind in (("annotations", "annotation"), ("identifications", "identification")):
            counts[f"{table}_verified"] = conn.exec_driver_sql(
                f"UPDATE {table} SET verified_by=reviewed_by, verified_at=coalesce(reviewed_at, modified), "
                f"status='posted' WHERE status IN ('accepted','merged')").rowcount
            counts[f"{table}_disagreed"] = conn.exec_driver_sql(
                f"INSERT OR IGNORE INTO disagreements (kind, target_id, user_id, comment, created) "
                f"SELECT ?, id, reviewed_by, NULL, coalesce(reviewed_at, modified) FROM {table} "
                f"WHERE status='rejected' AND reviewed_by IS NOT NULL AND reviewed_by != contributor_id",
                (kind,)).rowcount
            conn.exec_driver_sql(
                f"UPDATE {table} SET status='withdrawn' WHERE status='rejected' AND reviewed_by = contributor_id")
            conn.exec_driver_sql(f"UPDATE {table} SET status='posted' WHERE status IN ('rejected','submitted')")
    with _S(engine) as db:
        counts["fields"] = recompute_all(db)
        db.commit()
    return counts
