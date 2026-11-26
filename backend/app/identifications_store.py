"""Read helpers for identifications, usable outside request scope — the
counterpart of `annotations_store.py`, under the same publication rules."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from . import consensus
from .db import SessionLocal
from .models import Identification, User, public_name

# The determination's own columns, in DwC order. One list so the serializer,
# the create/update routes and the export cannot disagree about what an
# identification consists of.
IDENT_FIELDS = (
    "scientific_name", "taxon_rank", "identification_qualifier",
    "verbatim_identification", "identified_by", "identified_by_id",
    "date_identified", "identification_references", "identification_remarks",
    "scientific_name_id", "name_according_to",
)


def serialize(i: Identification, name: str | None,
              disagreements: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """`name` is the *publishable* name (models.public_name): None means the
    contributor has not opted in, never that there is no contributor."""
    out: dict[str, Any] = {
        "id": i.id,
        "occurrence_id": i.occurrence_id,
        "dataset_name": i.dataset_name,
    }
    out.update({f: getattr(i, f) for f in IDENT_FIELDS})
    out.update({
        "status": i.status,
        "license": i.license,
        "contributor_id": i.contributor_id,
        "contributor_name": name,
        "is_current": bool(i.is_current),
        "verified_by": i.verified_by,
        "verified_at": i.verified_at.isoformat() if i.verified_at else None,
        "created": i.created.isoformat() if i.created else None,
        "modified": i.modified.isoformat() if i.modified else None,
    })
    if disagreements is not None:
        out["disagreements"] = disagreements
    return out


def history_for_occurrence(occ_id: str) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """A record's published identifications, newest first — never its (legacy)
    drafts — and how its current determination was reached.

    Feeds `GET /api/occurrences/{id}`, which is unauthenticated and edge-cached,
    so a draft here would be published whatever the page rendered (see
    `annotations_store.history_for_occurrence`). Withdrawn rows *are* shipped:
    the history is the record of who said what."""
    with SessionLocal() as db:
        rows = db.execute(
            select(Identification, User)
            .join(User, Identification.contributor_id == User.id)
            .where(Identification.occurrence_id == occ_id, Identification.status != "draft")
            .order_by(Identification.created.desc(), Identification.id.desc())
        ).all()
        named = consensus.disagreements_for(db, "identification", [i.id for i, _ in rows])
        states = consensus.field_states(
            "identification", [i for i, _ in rows],
            {k: {d["user_id"] for d in v} for k, v in named.items()},
        )
        return ([serialize(i, public_name(u), named.get(i.id, [])) for i, u in rows],
                states.get(consensus.IDENT_FIELD))


def list_for_occurrence(occ_id: str) -> list[dict[str, Any]]:
    return history_for_occurrence(occ_id)[0]
