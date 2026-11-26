"""The public volunteer ranking.

The test DB is shared across modules, so these tests seed their own users and
assert on the *relative* order of those users rather than absolute ranks — other
modules' annotations land in the same table.
"""

from datetime import datetime, timedelta, timezone

import pytest

from tests.conftest import auth_header

CURATOR = "contributor@tbia.test"


# Fixture shorthand -> (status, is_current): "current" is a post carrying its
# field's shown value, "other" a post that does not (outvoted or disputed).
SHAPES = {"current": ("posted", True), "other": ("posted", False),
          "withdrawn": ("withdrawn", False), "draft": ("draft", False)}


def _seed(client, name, rows):
    """Create a user with annotations. rows: (occurrence_id, field, shape[, created]).
    `is_current` is set directly: what it means is consensus.py's business and
    test_consensus.py's; here it is the input to the counts."""
    from app.db import SessionLocal
    from app.models import Annotation, User

    with SessionLocal() as db:
        user = User(display_name=name, email=f"{name}@vol.test", role="contributor")
        db.add(user)
        db.commit()
        db.refresh(user)
        for row in rows:
            occ, field, shape = row[:3]
            status, current = SHAPES[shape]
            ann = Annotation(
                occurrence_id=occ, field=field, status=status, is_current=current,
                proposed_value="x", contributor_id=user.id,
            )
            if len(row) > 3:
                ann.created = row[3]
            db.add(ann)
        db.commit()
        return user.id


@pytest.fixture(scope="module")
def ranked(client):
    """Three volunteers with deliberately shaped contributions.

    a and b tie on current, so b must win on distinct records — that is the
    tiebreak the endpoint promises.
    """
    last_month = datetime.now(timezone.utc).replace(day=1) - timedelta(days=5)
    a = _seed(client, "vol-a", [
        ("occ-1", "f1", "current"), ("occ-1", "f2", "current"),  # same record twice
        ("occ-2", "f1", "current"), ("occ-2", "f2", "other"),
    ])
    b = _seed(client, "vol-b", [
        ("occ-3", "f1", "current"), ("occ-4", "f1", "current"), ("occ-5", "f1", "current"),
    ])
    c = _seed(client, "vol-c", [
        ("occ-6", "f1", "current"),
        ("occ-7", "f1", "other"), ("occ-8", "f1", "other"), ("occ-9", "f1", "other"),
        ("occ-10", "f1", "draft"),                       # never counted
        ("occ-12", "f1", "withdrawn"),                   # taken back: never counted
        ("occ-11", "f1", "current", last_month),         # outside range=month
    ])
    return {"a": a, "b": b, "c": c}


def _rows(client, ranked, **params):
    res = client.get("/api/volunteers", params={"limit": 100, **params})
    assert res.status_code == 200, res.text
    ids = set(ranked.values())
    return {r["user_id"]: r for r in res.json()["items"] if r["user_id"] in ids}


def test_ranking_counts_and_tiebreak(client, ranked):
    rows = _rows(client, ranked)
    a, b, c = rows[ranked["a"]], rows[ranked["b"]], rows[ranked["c"]]

    # drafts and withdrawn values are excluded from every column
    assert (a["n_current"], a["n_posted"], a["n_records"]) == (3, 4, 2)
    assert (b["n_current"], b["n_posted"], b["n_records"]) == (3, 3, 3)
    assert (c["n_current"], c["n_posted"], c["n_records"]) == (2, 5, 5)

    # a and b tie on current; b wins on distinct records
    assert b["rank"] < a["rank"] < c["rank"]


def test_drafts_are_never_counted(client, ranked):
    c = _rows(client, ranked)[ranked["c"]]
    # c has 7 annotations, one a draft and one withdrawn
    assert c["n_posted"] == 5
    assert "occ-10" not in str(c)


def test_records_counts_distinct_occurrences(client, ranked):
    a = _rows(client, ranked)[ranked["a"]]
    # 4 annotations across 2 records
    assert a["n_posted"] == 4 and a["n_records"] == 2


def test_month_range_excludes_older_work(client, ranked):
    c = _rows(client, ranked, range="month")[ranked["c"]]
    # the backdated current one drops out
    assert c["n_current"] == 1
    assert c["n_posted"] == 4


def test_names_are_withheld_until_opted_in(client, ranked):
    body = client.get("/api/volunteers", params={"limit": 100}).text
    assert "vol-a" not in body and "vol-b" not in body
    row = _rows(client, ranked)[ranked["a"]]
    assert row["name"] is None and row["anonymous"] is True

    from app.db import SessionLocal
    from app.models import User

    with SessionLocal() as db:
        u = db.get(User, ranked["a"])
        u.show_in_ranking = True
        db.add(u)
        db.commit()

    row = _rows(client, ranked)[ranked["a"]]
    assert row["name"] == "vol-a" and row["anonymous"] is False


def test_board_is_public(client):
    """The one annotation-side endpoint that must not 401."""
    assert client.get("/api/volunteers").status_code == 200
    assert client.get("/api/volunteers", params={"range": "month"}).status_code == 200
    # a bad range is rejected rather than silently treated as all-time
    assert client.get("/api/volunteers", params={"range": "week"}).status_code == 422


def test_opt_in_toggle(client):
    h = auth_header(client, CURATOR)
    assert client.get("/api/auth/me", headers=h).json()["show_in_ranking"] is False

    on = client.patch("/api/auth/me", headers=h, json={"show_in_ranking": True})
    assert on.status_code == 200 and on.json()["show_in_ranking"] is True
    assert client.get("/api/auth/me", headers=h).json()["show_in_ranking"] is True

    off = client.patch("/api/auth/me", headers=h, json={"show_in_ranking": False})
    assert off.json()["show_in_ranking"] is False


def test_opt_in_requires_auth(client):
    assert client.patch("/api/auth/me", json={"show_in_ranking": True}).status_code == 401
