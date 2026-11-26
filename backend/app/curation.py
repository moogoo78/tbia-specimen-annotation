"""Which records a curator speaks for.

A curator is an institution account: an admin links it to one registry code
(`users.institution_code`, e.g. HAST), and it may verify — and export — only
the records of that institution's datasets. An admin may do both anywhere.

An institution is a registry code, and nothing about an annotation knows it:
the code resolves to `tbia_dataset_id`s through `occurrences.load_registry()`
(the same resolution `/api/registry` and the institution report use), and the
record's own `tbia_dataset_id` comes from the occurrence store.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from . import duck
from .models import User

SECTIONS = ("institutions", "aggregators")


def sources(reg: dict) -> list[dict[str, Any]]:
    out = []
    for kind in SECTIONS:
        for code, ent in (reg.get(kind) or {}).items():
            out.append({"kind": kind, "code": code, "name": ent.get("name") or code,
                        "datasets": ent.get("datasets") or {}})
    return out


def find_source(reg: dict, key: str) -> dict[str, Any] | None:
    """`NMNS` or `institutions:NMNS`. A bare code prefers the institutions
    section, which is the curated one, over a discovered aggregator."""
    kind, _, code = key.rpartition(":")
    for src in sources(reg):
        if src["code"] == code and (not kind or src["kind"] == kind):
            return src
    return None


async def institution_datasets(code: str | None) -> set[str]:
    if not code:
        return set()
    from .api.occurrences import load_registry

    src = find_source(await load_registry(), code)
    return set(src["datasets"]) if src else set()


async def can_verify(user: User, occ_id: str) -> bool:
    if user.role == "admin":
        return True
    if user.role != "curator" or not user.institution_code:
        return False
    row = await duck.query_one("SELECT tbia_dataset_id FROM occurrence WHERE id = ?", [occ_id])
    return bool(row) and row["tbia_dataset_id"] in await institution_datasets(user.institution_code)


async def require_verify(user: User, occ_id: str) -> None:
    if not await can_verify(user, occ_id):
        raise HTTPException(
            status_code=403,
            detail="Only a curator of this record's institution (or an admin) may verify it",
        )


def require_curator(user: User) -> None:
    if user.role not in ("curator", "admin"):
        raise HTTPException(status_code=403, detail="Curator role required")


async def require_institution(user: User, code: str) -> None:
    """For institution-wide reads (the report CSV): their own code, or admin.
    `code` is the resolved registry code (`find_source(...)["code"]`)."""
    require_curator(user)
    if user.role != "admin" and user.institution_code != code:
        raise HTTPException(status_code=403, detail="Not your institution")


async def require_dataset(user: User, dataset_name: str) -> None:
    """For per-dataset exports: a dataset of their own institution, or admin."""
    require_curator(user)
    if user.role == "admin":
        return
    mine = await institution_datasets(user.institution_code)
    rows = await duck.query(
        "SELECT DISTINCT tbia_dataset_id FROM occurrence WHERE dataset_name = ?", [dataset_name]
    )
    ids = {r["tbia_dataset_id"] for r in rows}
    if not ids or not ids <= mine:
        raise HTTPException(status_code=403, detail="Not a dataset of your institution")
