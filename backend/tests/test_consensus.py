"""The community model (app/consensus.py): nobody reviews a post; the shown value
is the verified one, else the community's — one vote per person's latest post,
less the people who disagree, ties to the newest, nothing positive = disputed.

Each test uses its own field name on one record, so they cannot see each
other's rows in the shared session store."""

from datetime import datetime, timedelta
from types import SimpleNamespace

from app import consensus
from tests.conftest import auth_header

A = "contributor@tbia.test"
B = "curator@tbia.test"   # a curator is a contributor too
C = "admin@tbia.test"
OCC = "r3"


def _post(client, who, field, value, occ=OCC):
    res = client.post(f"/api/occurrences/{occ}/annotations", headers=auth_header(client, who),
                      json={"field": field, "proposed_value": value, "status": "posted"})
    assert res.status_code == 200, res.text
    return res.json()["id"]


def _state(client, field, occ=OCC):
    d = client.get(f"/api/occurrences/{occ}").json()
    rows = [a for a in d["annotations"] if a["field"] == field]
    current = {a["proposed_value"] for a in rows if a["is_current"]}
    return d["field_states"].get(field), current, rows


# ── the rule, as a pure function ────────────────────────────────────────────

def _row(i, who, value, minutes, status="posted", verified=None):
    t0 = datetime(2026, 1, 1)
    return SimpleNamespace(id=i, contributor_id=who, proposed_value=value, status=status,
                           created=t0 + timedelta(minutes=minutes),
                           verified_at=(t0 + timedelta(minutes=verified)) if verified is not None else None)


def test_decide_counts_people_not_rows():
    # One person posting the same value twice is still one vote, and their
    # *latest* post is the one that counts.
    rows = [_row(1, 1, "X", 0), _row(2, 1, "Y", 1), _row(3, 2, "X", 2)]
    d = consensus.decide("annotation", rows, {})
    t = d["tally"]
    assert t["x"]["votes"] == 1 and t["y"]["votes"] == 1
    # 1–1, so the newest wins: X (row 3, minute 2).
    assert d["basis"] == "consensus" and d["shown_id"] == 3
    assert d["current_ids"] == {3}


def test_decide_value_matching_ignores_case_and_spacing():
    rows = [_row(1, 1, "Taipei  City", 0), _row(2, 2, "taipei city", 1), _row(3, 3, "Keelung", 2)]
    d = consensus.decide("annotation", rows, {})
    assert d["shown_id"] == 2 and d["current_ids"] == {1, 2}


def test_decide_a_disagreement_can_dispute_a_lone_post():
    rows = [_row(1, 1, "X", 0)]
    assert consensus.decide("annotation", rows, {1: {2}})["basis"] == "disputed"
    assert consensus.decide("annotation", rows, {1: {2}})["current_ids"] == set()


def test_decide_verified_beats_a_majority():
    rows = [_row(1, 1, "X", 0), _row(2, 2, "X", 1), _row(3, 3, "Y", 2, verified=5)]
    d = consensus.decide("annotation", rows, {})
    assert d["basis"] == "verified" and d["shown_id"] == 3 and d["current_ids"] == {3}


def test_decide_withdrawn_rows_count_for_nothing():
    rows = [_row(1, 1, "X", 0, status="withdrawn"), _row(2, 2, "Y", 1)]
    d = consensus.decide("annotation", rows, {})
    assert d["shown_id"] == 2 and "x" not in d["tally"]


def test_decide_identifications_match_on_the_taicol_id():
    t0 = datetime(2026, 1, 1)
    mk = lambda i, who, name, nid, m: SimpleNamespace(  # noqa: E731
        id=i, contributor_id=who, scientific_name=name, scientific_name_id=nid, status="posted",
        created=t0 + timedelta(minutes=m), verified_at=None)
    rows = [mk(1, 1, "Rosa canina", "https://taicol.tw/name/1", 0),
            mk(2, 2, "Rosa canina L.", "https://taicol.tw/name/1", 1),
            mk(3, 3, "Rosa", None, 2)]
    d = consensus.decide("identification", rows, {})
    assert d["current_ids"] == {1, 2}


# ── through the API ─────────────────────────────────────────────────────────

def test_a_post_stands_and_agreeing_adds_a_vote(client):
    f = "t_agree"
    _post(client, A, f, "Nantou")
    st, cur, _ = _state(client, f)
    assert st["basis"] == "consensus" and st["votes"] == 1 and cur == {"Nantou"}
    _post(client, B, f, "nantou")  # agreeing = posting the same value
    st, _, rows = _state(client, f)
    assert st["votes"] == 2 and all(r["is_current"] for r in rows)


def test_disagreement_disputes_and_a_second_supporter_restores(client):
    f = "t_dispute"
    a = _post(client, A, f, "Puli")
    res = client.post(f"/api/annotations/{a}/disagree", headers=auth_header(client, B),
                      json={"comment": "label says Yuchi"})
    assert res.status_code == 200, res.text
    assert res.json()["disagreements"][0]["comment"] == "label says Yuchi"
    st, cur, _ = _state(client, f)
    assert st["basis"] == "disputed" and cur == set()

    _post(client, C, f, "Puli")  # 2 for, 1 against
    st, cur, _ = _state(client, f)
    assert st["basis"] == "consensus" and st["votes"] == 2 and st["disagree"] == 1
    assert cur == {"Puli"}

    # Retracting the disagreement leaves a clean majority.
    assert client.delete(f"/api/annotations/{a}/disagree",
                         headers=auth_header(client, B)).status_code == 200
    assert _state(client, f)[0]["disagree"] == 0


def test_cannot_disagree_with_yourself_or_a_draft(client):
    f = "t_self"
    a = _post(client, A, f, "Lugu")
    assert client.post(f"/api/annotations/{a}/disagree",
                       headers=auth_header(client, A)).status_code == 400
    draft = client.post(f"/api/occurrences/{OCC}/annotations", headers=auth_header(client, A),
                        json={"field": f, "proposed_value": "Draft", "status": "draft"}).json()["id"]
    assert client.post(f"/api/annotations/{draft}/disagree",
                       headers=auth_header(client, B)).status_code == 400


def test_disagree_then_post_the_alternative(client):
    """The iNaturalist move: say it is wrong, then say what it is."""
    f = "t_alt"
    a = _post(client, A, f, "Yuchi")
    client.post(f"/api/annotations/{a}/disagree", headers=auth_header(client, B))
    _post(client, B, f, "Puli")
    st, cur, _ = _state(client, f)
    # Yuchi: 1 − 1 = 0, Puli: 1 − 0 = 1.
    assert st["basis"] == "consensus" and cur == {"Puli"}


def test_withdrawing_hands_the_field_on(client):
    f = "t_withdraw"
    _post(client, A, f, "Old")
    b = _post(client, B, f, "New")
    assert _state(client, f)[1] == {"New"}  # tie → newest
    res = client.patch(f"/api/annotations/{b}", headers=auth_header(client, B),
                       json={"status": "withdrawn"})
    assert res.status_code == 200 and res.json()["status"] == "withdrawn"
    st, cur, rows = _state(client, f)
    assert cur == {"Old"}
    assert any(r["status"] == "withdrawn" for r in rows), "withdrawn stays in the history"
    # One way: a withdrawn value cannot be posted again, nor withdrawn twice.
    assert client.patch(f"/api/annotations/{b}", headers=auth_header(client, B),
                        json={"status": "posted"}).status_code == 400
    assert client.patch(f"/api/annotations/{b}", headers=auth_header(client, A),
                        json={"status": "withdrawn"}).status_code == 403


def test_verification_wins_and_moves(client):
    f = "t_verify"
    a = _post(client, A, f, "Majority")
    _post(client, C, f, "Majority")
    b = _post(client, B, f, "Minority")
    cur_h = auth_header(client, B)
    assert _state(client, f)[1] == {"Majority"}

    assert client.post(f"/api/annotations/{b}/verify", headers=cur_h).status_code == 200
    st, cur, _ = _state(client, f)
    assert st["basis"] == "verified" and cur == {"Minority"}

    # Verifying another un-verifies the first: one verified value per field.
    assert client.post(f"/api/annotations/{a}/verify", headers=cur_h).status_code == 200
    _, cur, rows = _state(client, f)
    assert cur == {"Majority"}
    assert [r["id"] for r in rows if r["verified_by"]] == [a]

    assert client.delete(f"/api/annotations/{a}/verify", headers=cur_h).status_code == 200
    assert _state(client, f)[0]["basis"] == "consensus"


def test_verifying_is_scoped_to_the_curators_institution(client):
    from app.db import SessionLocal
    from app.models import User

    a = _post(client, A, "t_scope", "Somewhere")
    cur_h, admin_h = auth_header(client, B), auth_header(client, C)

    def set_inst(code):
        with SessionLocal() as db:
            db.query(User).filter(User.email == B).update({"institution_code": code})
            db.commit()

    set_inst("HAST")  # an institution the fixture's records do not belong to
    try:
        assert client.post(f"/api/annotations/{a}/verify", headers=cur_h).status_code == 403
        assert client.get("/api/export/provider?dataset_name=DS-B",
                          headers=cur_h).status_code == 403
        set_inst(None)  # a curator linked to nothing verifies nothing
        assert client.post(f"/api/annotations/{a}/verify", headers=cur_h).status_code == 403
    finally:
        set_inst("TEST")
    assert client.post(f"/api/annotations/{a}/verify", headers=admin_h).status_code == 200
    assert client.post(f"/api/annotations/{a}/verify", headers=cur_h).status_code == 200


def test_a_contributor_cannot_verify(client):
    a = _post(client, B, "t_noverify", "Here")
    assert client.post(f"/api/annotations/{a}/verify",
                       headers=auth_header(client, A)).status_code == 403


def test_the_ranking_credits_values_the_record_shows(client):
    """`n_current` is posts carrying the shown value; an outvoted post counts as
    posted, not as current."""
    def mine(who):
        uid = client.get("/api/auth/me", headers=auth_header(client, who)).json()["id"]
        return client.get(f"/api/contributors/{uid}").json()

    before = mine(A)
    f = "t_rank"
    _post(client, B, f, "Winner")
    _post(client, C, f, "Winner")
    _post(client, A, f, "Loser")
    after = mine(A)
    assert after["n_posted"] == before["n_posted"] + 1
    assert after["n_current"] == before["n_current"]


# ── the move off the review queue ───────────────────────────────────────────

def test_migration_rewrites_the_review_queue_once(client):
    from sqlalchemy import select

    from app.db import SessionLocal, engine
    from app.models import Annotation, Disagreement, User

    with SessionLocal() as db:
        ids = {u.email: u.id for u in db.execute(select(User)).scalars()}
        a, rv = ids[A], ids[C]
        t = datetime(2025, 5, 1)

        def old(field, value, status, reviewer=None):
            row = Annotation(occurrence_id="r1", dataset_name="DS-A", field=field,
                             proposed_value=value, status=status, contributor_id=a,
                             reviewed_by=reviewer, reviewed_at=t if reviewer else None,
                             created=t, modified=t)
            db.add(row)
            return row

        rows = {
            "submitted": old("m_sub", "S", "submitted"),
            "accepted": old("m_acc", "A", "accepted", rv),
            "merged": old("m_mer", "M", "merged", rv),
            "rejected": old("m_rej", "R", "rejected", rv),
            "self_rejected": old("m_self", "X", "rejected", a),
        }
        reviewer_user = User(email="old-reviewer@tbia.test", display_name="Old Reviewer",
                             role="reviewer")
        db.add(reviewer_user)
        db.commit()
        row_ids = {k: r.id for k, r in rows.items()}
        old_uid = reviewer_user.id

    try:
        moved = consensus.migrate_review_queue(engine)
        assert moved and moved["annotations_verified"] == 2 and moved["annotations_disagreed"] == 1
        assert moved["reviewers_to_curators"] == 1
        with SessionLocal() as db:
            got = {k: db.get(Annotation, i) for k, i in row_ids.items()}
            assert got["submitted"].status == "posted" and got["submitted"].is_current
            assert got["accepted"].verified_by == rv and got["accepted"].is_current
            assert got["merged"].status == "posted" and got["merged"].verified_at is not None
            assert got["rejected"].status == "posted" and not got["rejected"].is_current
            assert db.execute(select(Disagreement).where(
                Disagreement.target_id == row_ids["rejected"])).scalar_one().user_id == rv
            assert got["self_rejected"].status == "withdrawn"
            assert db.get(User, old_uid).role == "curator"

        assert consensus.migrate_review_queue(engine) is None  # idempotent
    finally:
        with SessionLocal() as db:
            db.query(Disagreement).filter(Disagreement.target_id.in_(row_ids.values())).delete()
            db.query(Annotation).filter(Annotation.id.in_(row_ids.values())).delete()
            db.query(User).filter(User.id == old_uid).delete()
            db.commit()
