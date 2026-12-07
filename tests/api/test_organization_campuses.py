"""Organization onboarding must create a usable campus without platform intervention."""

import importlib

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.commercial import db as database
from deeptutor.commercial.security import create_session, verify_password


@pytest.fixture
def campus_api(tmp_path, monkeypatch):
    db = database.CommercialDatabase(tmp_path / "commercial.db")
    monkeypatch.setattr(database, "_instance", db)
    monkeypatch.setenv("DEEPTUTOR_COMMERCIAL_JWT_SECRET", "organization-campus-test-secret")
    module = importlib.import_module("deeptutor.commercial.router")
    monkeypatch.setattr(module, "db", db)
    now = database.utcnow()
    with db.transaction() as conn:
        for oid in ("org-a", "org-b"):
            conn.execute(
                "INSERT INTO organizations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (oid, oid.upper(), oid, "active", "", "", 1, "", 5, now, now),
            )
            conn.execute(
                "INSERT INTO wallets VALUES (?,?,?,?,?)", (f"wallet-{oid}", oid, 0, 0, now)
            )
    app = FastAPI()
    app.include_router(module.router, prefix="/commercial")
    client = TestClient(app)
    token = create_session(
        {
            "sub": "org-admin",
            "organization_id": "org-a",
            "role": "organization_admin",
            "username": "owner",
            "display_name": "机构管理员",
        }
    )
    client.headers["Authorization"] = f"Bearer {token}"
    return client, db


def campus_body(code="CAMPUS-A", username="campus-admin"):
    return {
        "name": "第一校区",
        "code": code,
        "device_limit": 3,
        "administrator": {
            "username": username,
            "password": "password-123",
            "display_name": "校区负责人",
        },
    }


def test_create_campus_includes_working_first_admin(campus_api):
    client, db = campus_api
    response = client.post("/commercial/organization/campuses", json=campus_body())
    assert response.status_code == 201, response.text
    campus = response.json()
    assert campus["organization_id"] == "org-a"
    staff = db.one("SELECT * FROM staff_accounts WHERE campus_id=?", (campus["id"],))
    assert staff["role"] == "campus_admin"
    assert verify_password("password-123", staff["password_hash"])
    assert "password" not in response.text
    dashboard = client.get("/commercial/organization/dashboard").json()
    assert dashboard["campuses"][0]["has_admin"] is True
    assert client.post(f"/commercial/organization/campuses/{campus['id']}/enter").status_code == 200
    login = client.post(
        "/commercial/client/login",
        json={
            "username": "campus-admin",
            "password": "password-123",
            "device_code": "device-test",
            "device_name": "测试电脑",
        },
    )
    assert login.status_code == 200, login.text


def test_device_limit_failure_rolls_back_campus_and_account(campus_api):
    client, db = campus_api
    assert client.post("/commercial/organization/campuses", json=campus_body()).status_code == 201
    response = client.post(
        "/commercial/organization/campuses", json=campus_body("CAMPUS-B", "second-admin")
    )
    assert response.status_code == 400, response.text
    assert len(db.query("SELECT id FROM campuses")) == 1
    assert len(db.query("SELECT id FROM staff_accounts")) == 1


def test_duplicate_admin_rolls_back_new_campus(campus_api):
    client, db = campus_api
    body = campus_body()
    body["device_limit"] = 1
    assert client.post("/commercial/organization/campuses", json=body).status_code == 201
    body["code"] = "CAMPUS-B"
    assert client.post("/commercial/organization/campuses", json=body).status_code == 409
    assert len(db.query("SELECT id FROM campuses")) == 1


def test_organization_cannot_choose_another_owner(campus_api):
    client, db = campus_api
    body = {**campus_body(), "organization_id": "org-b"}
    assert client.post("/commercial/organization/campuses", json=body).status_code == 422
    assert db.query("SELECT id FROM campuses") == []


@pytest.mark.parametrize("field,value", [("name", "   "), ("code", "  ")])
def test_blank_campus_details_are_rejected(campus_api, field, value):
    client, db = campus_api
    body = {**campus_body(), field: value}
    assert client.post("/commercial/organization/campuses", json=body).status_code == 422
    assert db.query("SELECT id FROM campuses") == []


def test_bootstrap_existing_campus_stays_within_organization(campus_api):
    client, db = campus_api
    now = database.utcnow()
    with db.transaction() as conn:
        for cid, oid in (("own", "org-a"), ("other", "org-b")):
            conn.execute(
                "INSERT INTO campuses VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (cid, oid, cid.upper(), cid, "active", 0, 0, "", 1, now, now),
            )
    account = campus_body()["administrator"]
    assert (
        client.post(
            "/commercial/organization/campuses/other/admin-account", json=account
        ).status_code
        == 404
    )
    assert (
        client.post("/commercial/organization/campuses/own/admin-account", json=account).status_code
        == 201
    )
    assert (
        client.post(
            "/commercial/organization/campuses/own/admin-account",
            json={**account, "username": "second-admin"},
        ).status_code
        == 409
    )
    assert len(db.query("SELECT id FROM staff_accounts")) == 1
    assert client.post("/commercial/organization/campuses/own/enter").status_code == 200


def test_only_active_organization_admin_can_create_campus(campus_api):
    client, db = campus_api
    client.headers.pop("Authorization")
    assert client.post("/commercial/organization/campuses", json=campus_body()).status_code == 401
    token = create_session({"sub": "teacher", "role": "teacher", "organization_id": "org-a"})
    client.headers["Authorization"] = f"Bearer {token}"
    assert client.post("/commercial/organization/campuses", json=campus_body()).status_code == 403
    token = create_session(
        {
            "sub": "admin",
            "role": "organization_admin",
            "organization_id": "org-a",
            "username": "owner",
        }
    )
    client.headers["Authorization"] = f"Bearer {token}"
    with db.transaction() as conn:
        conn.execute("UPDATE organizations SET status='disabled' WHERE id='org-a'")
    assert client.post("/commercial/organization/campuses", json=campus_body()).status_code == 403
