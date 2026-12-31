from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app


def citizen_payload() -> dict[str, str]:
    return {
        "full_name": "Awa Test",
        "phone": f"+221{uuid4().int % 10**9:09d}",
        "email": f"{uuid4().hex}@example.com",
        "password": "correct-horse-battery",
    }


def test_health_endpoint():
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_public_registration_forces_citizen_role():
    payload = citizen_payload()
    with TestClient(app) as client:
        response = client.post("/api/v1/auth/register", json={**payload, "role": "admin"})
    assert response.status_code == 201
    assert response.json()["role"] == "citizen"


def test_duplicate_phone_is_rejected():
    payload = citizen_payload()
    with TestClient(app) as client:
        assert client.post("/api/v1/auth/register", json=payload).status_code == 201
        duplicate = {**payload, "email": f"{uuid4().hex}@example.com"}
        response = client.post("/api/v1/auth/register", json=duplicate)
    assert response.status_code == 409


def test_login_and_protected_profile():
    payload = citizen_payload()
    with TestClient(app) as client:
        client.post("/api/v1/auth/register", json=payload)
        login = client.post(
            "/api/v1/auth/login", json={"phone": payload["phone"], "password": payload["password"]}
        )
        token = login.json()["access_token"]
        profile = client.get("/api/v1/users/me", headers={"Authorization": f"Bearer {token}"})
        denied = client.get("/api/v1/admin/users", headers={"Authorization": f"Bearer {token}"})
    assert login.status_code == 200
    assert profile.status_code == 200
    assert denied.status_code == 403


def test_refresh_token_rotation_and_reuse_rejection():
    payload = citizen_payload()
    with TestClient(app) as client:
        client.post("/api/v1/auth/register", json=payload)
        client.post(
            "/api/v1/auth/login", json={"phone": payload["phone"], "password": payload["password"]}
        )
        refresh = client.cookies.get("teranga_refresh")
        rotated = client.post("/api/v1/auth/refresh")
        replacement = client.cookies.get("teranga_refresh")
        client.cookies.set("teranga_refresh", refresh, path="/api/v1/auth")
        reused = client.post("/api/v1/auth/refresh")
    assert rotated.status_code == 200
    assert replacement != refresh
    assert reused.status_code == 401
