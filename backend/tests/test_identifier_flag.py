"""The identifier flag: a per-user permission beside the role, granted by an
admin, that alone lets someone record a determination."""

from tests.conftest import auth_header
from tests.test_identifications import ADMIN, BODY, CURATOR, OCC, REVIEWER, made  # noqa: F401


def _user_id(client, email):
    return client.get("/api/auth/me", headers=auth_header(client, email)).json()["id"]


def _post(client, email):
    return client.post(f"/api/occurrences/{OCC}/identifications",
                       headers=auth_header(client, email), json=BODY)


def test_me_reports_the_flag(client):
    assert client.get("/api/auth/me", headers=auth_header(client, CURATOR)).json()["is_identifier"] is True
    assert client.get("/api/auth/me", headers=auth_header(client, REVIEWER)).json()["is_identifier"] is False


def test_without_the_flag_no_determination(client, made):
    # The reviewer role does not imply it.
    res = _post(client, REVIEWER)
    assert res.status_code == 403
    assert "Identifier" in res.json()["detail"]


def test_admin_may_always_identify(client, made):
    res = _post(client, ADMIN)
    assert res.status_code == 200, res.text
    made.append(res.json()["id"])


def test_admin_grants_and_withdraws(client, made):
    adm = auth_header(client, ADMIN)
    rid = _user_id(client, REVIEWER)
    try:
        res = client.patch(f"/api/admin/users/{rid}", headers=adm, json={"is_identifier": True})
        assert res.status_code == 200 and res.json()["is_identifier"] is True
        # Curator and identifier at once: the flag sits beside the role.
        assert res.json()["role"] == "curator"
        ok = _post(client, REVIEWER)
        assert ok.status_code == 200, ok.text
        made.append(ok.json()["id"])

        client.patch(f"/api/admin/users/{rid}", headers=adm, json={"is_identifier": False})
        assert _post(client, REVIEWER).status_code == 403
        # What they already identified is untouched by the withdrawal.
        mine = client.get("/api/identifications?mine=true", headers=auth_header(client, REVIEWER)).json()
        assert any(i["id"] == ok.json()["id"] for i in mine["items"])
    finally:
        client.patch(f"/api/admin/users/{rid}", headers=adm, json={"is_identifier": False})


def test_user_admin_is_admin_only(client):
    for who in (CURATOR, REVIEWER):
        h = auth_header(client, who)
        assert client.get("/api/admin/users", headers=h).status_code == 403
        assert client.patch(f"/api/admin/users/{_user_id(client, who)}", headers=h,
                            json={"is_identifier": True}).status_code == 403
    assert client.get("/api/admin/users").status_code == 401


def test_list_filters(client):
    adm = auth_header(client, ADMIN)
    rows = client.get("/api/admin/users?identifiers=true", headers=adm).json()["items"]
    assert [u["email"] for u in rows] == [CURATOR]
    rows = client.get("/api/admin/users?q=Cai", headers=adm).json()["items"]
    assert [u["email"] for u in rows] == [REVIEWER]
    assert client.patch("/api/admin/users/999999", headers=adm,
                        json={"is_identifier": True}).status_code == 404


def test_me_patch_cannot_set_the_flag(client):
    h = auth_header(client, REVIEWER)
    client.patch("/api/auth/me", headers=h, json={"is_identifier": True})
    assert client.get("/api/auth/me", headers=h).json()["is_identifier"] is False


def test_list_carries_counts_and_sorts(client, made):
    adm = auth_header(client, ADMIN)
    cur = auth_header(client, CURATOR)
    sub = client.post(f"/api/occurrences/{OCC}/identifications", headers=cur, json=BODY).json()
    made.append(sub["id"])
    rows = client.get("/api/admin/users?sort=identifications", headers=adm).json()["items"]
    top = rows[0]
    # Most identifications first.
    assert top["email"] == CURATOR and top["n_identifications"] >= 1
    # Posted and the record's only determination by them: current at once.
    assert top["n_identifications_current"] >= 1
    names = [u["display_name"] for u in client.get("/api/admin/users?sort=-name", headers=adm).json()["items"]]
    assert names == sorted(names, key=str.lower, reverse=True)
    assert client.get("/api/admin/users?role=curator", headers=adm).json()["total"] == 1
    assert client.get("/api/admin/users?sort=bogus", headers=adm).status_code == 422


def test_detail(client, made):
    adm = auth_header(client, ADMIN)
    cur = auth_header(client, CURATOR)
    sub = client.post(f"/api/occurrences/{OCC}/identifications", headers=cur, json=BODY).json()
    made.append(sub["id"])
    uid = _user_id(client, CURATOR)
    d = client.get(f"/api/admin/users/{uid}", headers=adm).json()
    assert d["user"]["email"] == CURATOR and d["user"]["is_identifier"] is True
    assert d["identifications_by_status"].get("posted", 0) >= 1
    assert any(i["id"] == sub["id"] for i in d["recent_identifications"])
    assert client.get(f"/api/admin/users/{uid}", headers=cur).status_code == 403
    assert client.get("/api/admin/users/999999", headers=adm).status_code == 404


def test_sign_in_is_stamped(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(type(settings), "dev_login_enabled", property(lambda s: True))
    assert client.post("/api/auth/dev-login", json={"email": REVIEWER}).status_code == 200
    adm = auth_header(client, ADMIN)
    u = client.get(f"/api/admin/users/{_user_id(client, REVIEWER)}", headers=adm).json()["user"]
    assert u["last_login_at"] is not None


def test_admin_sets_role_and_institution(client):
    """The curator role is an institution account: the admin links it to a
    registry code, which must exist, and cannot change their own role."""
    adm = auth_header(client, ADMIN)
    uid = _user_id(client, CURATOR)
    try:
        res = client.patch(f"/api/admin/users/{uid}", headers=adm,
                           json={"role": "curator", "institution_code": "TEST"})
        assert res.status_code == 200, res.text
        assert res.json()["role"] == "curator" and res.json()["institution_code"] == "TEST"
        assert client.patch(f"/api/admin/users/{uid}", headers=adm,
                            json={"institution_code": "NOPE"}).status_code == 400
        assert client.patch(f"/api/admin/users/{uid}", headers=adm,
                            json={"role": "reviewer"}).status_code == 400
        cleared = client.patch(f"/api/admin/users/{uid}", headers=adm, json={"institution_code": ""})
        assert cleared.json()["institution_code"] is None
        me = _user_id(client, ADMIN)
        assert client.patch(f"/api/admin/users/{me}", headers=adm,
                            json={"role": "contributor"}).status_code == 400
    finally:
        client.patch(f"/api/admin/users/{uid}", headers=adm,
                     json={"role": "contributor", "institution_code": ""})
