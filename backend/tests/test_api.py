from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_db
from app.db import engine as configured_engine
from app.main import app
from app.models import Role, User

test_engine = (
    configured_engine
    if configured_engine.dialect.name == "mysql"
    else create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
)
TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)


def override_db():
    with TestSession() as session:
        yield session


@pytest.fixture(autouse=True)
def isolated_database():
    Base.metadata.drop_all(test_engine)
    Base.metadata.create_all(test_engine)
    app.dependency_overrides[get_db] = override_db
    yield
    app.dependency_overrides.clear()
    Base.metadata.drop_all(test_engine)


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


def test_last_active_admin_cannot_be_disabled():
    payload = citizen_payload()
    with TestClient(app) as client:
        created = client.post("/api/v1/auth/register", json=payload).json()
        with TestSession.begin() as db:
            user = db.scalar(select(User).where(User.id == created["id"]))
            assert user is not None
            user.role = Role.admin
        login = client.post(
            "/api/v1/auth/login", json={"phone": payload["phone"], "password": payload["password"]}
        )
        response = client.patch(
            f"/api/v1/admin/users/{created['id']}/activation",
            json={"is_active": False},
            headers={"Authorization": f"Bearer {login.json()['access_token']}"},
        )
    assert response.status_code == 409


def test_appointment_proposal_has_visible_history():
    payload = citizen_payload()
    start = datetime.now(UTC) + timedelta(days=2)
    with TestClient(app) as client:
        client.post("/api/v1/auth/register", json=payload)
        login = client.post(
            "/api/v1/auth/login", json={"phone": payload["phone"], "password": payload["password"]}
        )
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        created = client.post(
            "/api/v1/requests",
            headers=headers,
            json={
                "description": "L’ordinateur ne démarre plus depuis hier.",
                "equipment_type": "ordinateur",
                "brand_model": "Modèle A",
                "service_type": "diagnosis",
                "intervention_mode": "remote",
            },
        )
        appointment = client.post(
            f"/api/v1/requests/{created.json()['id']}/appointments",
            headers=headers,
            json={
                "starts_at": start.isoformat(),
                "ends_at": (start + timedelta(hours=1)).isoformat(),
                "mode": "remote",
            },
        )
        history = client.get(
            f"/api/v1/appointments/{appointment.json()['id']}/events", headers=headers
        )
    assert appointment.status_code == 201
    assert history.status_code == 200
    assert [event["status"] for event in history.json()] == ["proposed"]
