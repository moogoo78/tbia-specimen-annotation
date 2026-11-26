"""Seed the SQLite schema + demo user rows (idempotent). Run: python -m app.seed

Sign-in is ORCID-only, so these rows carry no password — they exist so local
dev and the test suite have deterministic users to reference by role/email.
Real users are created automatically on first ORCID sign-in (see api/auth.py)."""

from __future__ import annotations

from sqlalchemy import select

from .db import SessionLocal, init_db
from .models import User

# (email, display_name, role, is_identifier, institution_code) — no passwords;
# ORCID-only auth. The contributor holds the identifier flag and the curator
# does not, so dev and the tests have one of each side of it. The curator speaks
# for BRMAS (Academia Sinica, which holds HAST) — a registry.json *code*, not a
# collection acronym; test_seed_registry checks it resolves. The test fixture's
# datasets are not in the registry, so a test that needs one in scope sets it.
DEMO_USERS = [
    ("contributor@tbia.test", "Ada Contributor", "contributor", True, None),
    ("curator@tbia.test", "Cai Curator", "curator", False, "BRMAS"),
    ("admin@tbia.test", "Ola Admin", "admin", False, None),
]
# Demo emails from before the review queue was retired, renamed in this order
# so an existing dev store keeps each person's work under the same person:
# the old "curator" was a contributor, the old reviewer is the new curator.
RENAMED = [
    ("curator@tbia.test", "contributor@tbia.test", "Ada Curator"),
    ("reviewer@tbia.test", "curator@tbia.test", "Rex Reviewer"),
]


def seed() -> None:
    init_db()
    with SessionLocal() as db:
        for old, new, old_name in RENAMED:
            row = db.execute(
                select(User).where(User.email == old, User.display_name == old_name)
            ).scalar_one_or_none()
            if row and not db.execute(select(User).where(User.email == new)).scalar_one_or_none():
                row.email = new
                db.flush()
        for email, name, role, ident, inst in DEMO_USERS:
            exists = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
            if exists:
                # Demo rows only; real users are an admin's call.
                exists.display_name, exists.role = name, role
                exists.is_identifier, exists.institution_code = ident, inst
                continue
            db.add(User(email=email, display_name=name, role=role, is_identifier=ident,
                        institution_code=inst))
        db.commit()
    print("Seeded demo user rows (ORCID-only auth — no passwords):")
    for email, _, role, ident, inst in DEMO_USERS:
        extra = "".join([", identifier" if ident else "", f", {inst}" if inst else ""])
        print(f"  {email:22} ({role}{extra})")


if __name__ == "__main__":
    seed()
