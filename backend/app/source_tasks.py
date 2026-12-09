"""Records a local source is already working on, which course assignment must skip.

A local dataset (see ``ingest/append_local.py``) comes from a system that runs its
own volunteer work. NatureDB assigns PPI sheets to volunteers too, so a PPI record
with a NatureDB volunteer task — completed, or still assigned — is work done or
under way there, and dealing it out to a student here would put two people on one
sheet. ``assignments.candidates`` therefore leaves these ids out.

The list is not in the occurrence store, deliberately. Tasks change whenever
someone in NatureDB assigns or finishes a sheet; the store is rebuilt rarely, and a
column there would go stale between rebuilds, which is exactly when two systems
would collide. Instead the registry entry names a small file the source exports::

    "local": { ..., "id_prefix": "ppi-", "tasks_file": "local/ppi-volunteer-tasks.json" }

written by NatureDB's ``scripts/script-export-ppi-volunteer-tasks.py``::

    {"source": "naturedb", "tasks": [{"unit_id": 134607, "status": "completed"}, ...]}

A record id is ``id_prefix`` + ``unit_id``, the same key ``append_local`` gives the
row. Both files are re-read when they change, so a refresh is copying a new file
into ``data/local/`` — no rebuild, no restart. A missing or unreadable file means
"nothing held", logged once per change: a stale export must not stop a teacher
assigning, it only lets the old behaviour through.

This filters course assignment only. Explore, the record page and annotating are
untouched: the record is still open to anyone who finds it, as it is in NatureDB.
"""
import json
import logging
import os

from .config import DATA

log = logging.getLogger("source_tasks")

REGISTRY_PATH = os.path.join(DATA, "registry.json")

# The statuses that mean "someone there has it". Anything else NatureDB grows
# later (a cancelled task, say) is not held until it is listed here.
HELD_STATUSES = frozenset({"assigned", "completed"})

_cache: tuple[tuple, frozenset[str]] | None = None


def _mtime(path: str) -> float | None:
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def _sources() -> list[tuple[str, str]]:
    """(tasks file path, id prefix) for each local dataset that names one."""
    try:
        with open(REGISTRY_PATH, encoding="utf-8") as fh:
            reg = json.load(fh)
    except (OSError, ValueError):
        return []
    out = []
    for section in ("institutions", "aggregators"):
        for src in (reg.get(section) or {}).values():
            for ds in (src.get("datasets") or {}).values():
                local = ds.get("local") or {}
                if local.get("tasks_file") and local.get("id_prefix"):
                    out.append((os.path.join(DATA, local["tasks_file"]), local["id_prefix"]))
    return out


def _load(path: str, prefix: str) -> set[str]:
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        return {
            f"{prefix}{t['unit_id']}"
            for t in doc.get("tasks", [])
            if t.get("status") in HELD_STATUSES and t.get("unit_id") is not None
        }
    except FileNotFoundError:
        log.warning("%s missing; no records held for its source", path)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        log.warning("%s unreadable (%s); no records held for its source", path, exc)
    return set()


def held_ids() -> frozenset[str]:
    """Every record id a local source's own volunteers have, re-read on change."""
    global _cache
    sources = _sources()
    key = (_mtime(REGISTRY_PATH),) + tuple((p, x, _mtime(p)) for p, x in sources)
    if _cache is None or _cache[0] != key:
        ids: set[str] = set()
        for path, prefix in sources:
            ids |= _load(path, prefix)
        _cache = (key, frozenset(ids))
    return _cache[1]
