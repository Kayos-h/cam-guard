"""P2 auth tests: registration, login, tenant isolation, and RBAC."""

import re

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.config import settings
from app.database import _make_engine, get_db, init_db
from app.main import app


def _setup(tmp_path, monkeypatch, *, auth_enabled: bool = True):
    monkeypatch.setattr(settings, "auth_enabled", auth_enabled)
    monkeypatch.setattr(settings, "auth_secret", "test-secret-not-for-production-123456")
    monkeypatch.setattr(settings, "rate_limit_per_minute", 0)
    eng = _make_engine(f"sqlite:///{(tmp_path / 'auth.db').as_posix()}")
    monkeypatch.setattr("app.database.engine", eng)
    init_db(eng)

    def override_get_db():
        with Session(eng) as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), eng


def _register(client: TestClient, org: str, email: str, password: str = "password123") -> dict:
    response = client.post(
        "/auth/register",
        json={"organization_name": org, "email": email, "password": password},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_register_login_me_and_auth_config(tmp_path, monkeypatch) -> None:
    client, eng = _setup(tmp_path, monkeypatch)
    try:
        with client:
            config = client.get("/auth/config")
            assert config.status_code == 200
            assert config.json()["enabled"] is True

            registered = _register(client, "Acme Retail", "Owner@Acme.com")
            assert registered["user"]["role"] == "owner"
            assert registered["user"]["email"] == "owner@acme.com"
            token = registered["access_token"]

            me = client.get("/auth/me", headers=_headers(token))
            assert me.status_code == 200
            assert me.json()["organization_name"] == "Acme Retail"
            assert me.json()["email"] == "owner@acme.com"

            login = client.post(
                "/auth/login",
                json={"email": "owner@acme.com", "password": "password123"},
            )
            assert login.status_code == 200
            assert login.json()["user"]["id"] == registered["user"]["id"]

            bad_login = client.post(
                "/auth/login",
                json={"email": "owner@acme.com", "password": "wrong-password"},
            )
            assert bad_login.status_code == 401

            assert client.get("/portfolios").status_code == 401
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_tenant_isolation_between_organizations(tmp_path, monkeypatch) -> None:
    client, eng = _setup(tmp_path, monkeypatch)
    try:
        with client:
            org_a = _register(client, "Org A", "a@example.com")
            org_b = _register(client, "Org B", "b@example.com")
            headers_a = _headers(org_a["access_token"])
            headers_b = _headers(org_b["access_token"])

            portfolio_a = client.post(
                "/portfolios", json={"name": "A Portfolio"}, headers=headers_a
            )
            assert portfolio_a.status_code == 201, portfolio_a.text
            assert portfolio_a.json()["organization_id"] == org_a["user"]["organization_id"]

            portfolio_b = client.post(
                "/portfolios", json={"name": "B Portfolio"}, headers=headers_b
            )
            assert portfolio_b.status_code == 201, portfolio_b.text

            # Each tenant sees only its own portfolio.
            list_a = client.get("/portfolios", headers=headers_a).json()
            assert [item["name"] for item in list_a] == ["A Portfolio"]
            list_b = client.get("/portfolios", headers=headers_b).json()
            assert [item["name"] for item in list_b] == ["B Portfolio"]

            # Cross-tenant IDs return 404 rather than leaking existence.
            assert (
                client.get(
                    f"/portfolios/{portfolio_b.json()['id']}", headers=headers_a
                ).status_code
                == 404
            )
            assert (
                client.get(
                    f"/portfolios/{portfolio_a.json()['id']}/dashboard", headers=headers_b
                ).status_code
                == 404
            )

            # Cross-tenant store access is also blocked.
            store_a = client.post(
                f"/portfolios/{portfolio_a.json()['id']}/stores",
                json={"name": "A Store"},
                headers=headers_a,
            )
            assert store_a.status_code == 201
            assert (
                client.get(f"/stores/{store_a.json()['id']}", headers=headers_b).status_code
                == 404
            )
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_role_based_write_and_admin_permissions(tmp_path, monkeypatch) -> None:
    client, eng = _setup(tmp_path, monkeypatch)
    try:
        with client:
            owner = _register(client, "Role Org", "owner@roles.com")
            owner_headers = _headers(owner["access_token"])

            viewer = client.post(
                "/auth/users",
                json={"email": "viewer@roles.com", "password": "password123", "role": "viewer"},
                headers=owner_headers,
            )
            assert viewer.status_code == 201, viewer.text
            analyst = client.post(
                "/auth/users",
                json={"email": "analyst@roles.com", "password": "password123", "role": "analyst"},
                headers=owner_headers,
            )
            assert analyst.status_code == 201

            viewer_token = client.post(
                "/auth/login",
                json={"email": "viewer@roles.com", "password": "password123"},
            ).json()["access_token"]
            analyst_token = client.post(
                "/auth/login",
                json={"email": "analyst@roles.com", "password": "password123"},
            ).json()["access_token"]

            viewer_headers = _headers(viewer_token)
            analyst_headers = _headers(analyst_token)

            # Viewer can read but not create.
            assert client.get("/portfolios", headers=viewer_headers).status_code == 200
            assert (
                client.post(
                    "/portfolios", json={"name": "Viewer Portfolio"}, headers=viewer_headers
                ).status_code
                == 403
            )

            # Analyst can create portfolios but cannot manage users.
            created = client.post(
                "/portfolios", json={"name": "Analyst Portfolio"}, headers=analyst_headers
            )
            assert created.status_code == 201
            assert client.get("/auth/users", headers=analyst_headers).status_code == 403
            assert client.get("/auth/users", headers=owner_headers).status_code == 200

            # Deactivating a user blocks future requests with their token.
            viewer_id = viewer.json()["id"]
            deactivated = client.patch(
                f"/auth/users/{viewer_id}",
                json={"is_active": False},
                headers=owner_headers,
            )
            assert deactivated.status_code == 200
            assert client.get("/portfolios", headers=viewer_headers).status_code == 401
    finally:
        app.dependency_overrides.clear()
        eng.dispose()


def test_email_verification_and_password_reset_flow(tmp_path, monkeypatch) -> None:
    client, eng = _setup(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "email_verification_required", True)
    monkeypatch.setattr("app.api.auth.smtp_configured", lambda: True)
    sent: list[dict[str, object]] = []

    def fake_send_email(to_email, subject, body, attachments=None):
        sent.append(
            {
                "to": to_email,
                "subject": subject,
                "body": body,
                "attachments": attachments or [],
            }
        )

    monkeypatch.setattr("app.api.auth.send_email", fake_send_email)
    try:
        with client:
            registered = _register(client, "Verify Org", "verify@example.com")
            assert registered["user"]["email_verified"] is False
            assert sent and sent[-1]["subject"] == "Verify your LeaseLens email"
            token = re.search(r"verify_token=([A-Za-z0-9_\-]+)", str(sent[-1]["body"]))
            assert token is not None

            blocked = client.post(
                "/auth/login",
                json={"email": "verify@example.com", "password": "password123"},
            )
            assert blocked.status_code == 403
            assert blocked.json()["detail"]["code"] == "EMAIL_UNVERIFIED"

            verified = client.post("/auth/verify-email", json={"token": token.group(1)})
            assert verified.status_code == 200, verified.text

            login = client.post(
                "/auth/login",
                json={"email": "verify@example.com", "password": "password123"},
            )
            assert login.status_code == 200

            forgot = client.post(
                "/auth/forgot-password", json={"email": "verify@example.com"}
            )
            assert forgot.status_code == 202
            reset_match = re.search(
                r"reset_token=([A-Za-z0-9_\-]+)", str(sent[-1]["body"])
            )
            assert reset_match is not None

            reset = client.post(
                "/auth/reset-password",
                json={"token": reset_match.group(1), "new_password": "newpassword456"},
            )
            assert reset.status_code == 200, reset.text

            old_login = client.post(
                "/auth/login",
                json={"email": "verify@example.com", "password": "password123"},
            )
            assert old_login.status_code == 401
            new_login = client.post(
                "/auth/login",
                json={"email": "verify@example.com", "password": "newpassword456"},
            )
            assert new_login.status_code == 200
    finally:
        app.dependency_overrides.clear()
        eng.dispose()
