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
from app.models import Procedure, RequestStatus, Role, SupportRequest, User
from app.routes import issue_access_token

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


def stored_user(role: Role) -> tuple[int, str]:
    with TestSession.begin() as db:
        user = User(
            full_name=f"Utilisateur {uuid4().hex[:8]}",
            phone=f"+221{uuid4().int % 10**9:09d}",
            password_hash="test-only-hash",
            role=role,
        )
        db.add(user)
        db.flush()
        return user.id, issue_access_token(user)


def stored_request(citizen_id: int, technician_id: int | None, status: RequestStatus) -> int:
    with TestSession.begin() as db:
        item = SupportRequest(
            citizen_id=citizen_id,
            technician_id=technician_id,
            description="Demande de test avec un problème décrit.",
            equipment_type="ordinateur",
            service_type="diagnosis",
            intervention_mode="remote",
            status=status,
        )
        db.add(item)
        db.flush()
        return item.id


def test_health_endpoint():
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["x-request-id"]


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


def test_login_is_temporarily_limited_after_repeated_failures():
    payload = citizen_payload()
    with TestClient(app) as client:
        client.post("/api/v1/auth/register", json=payload)
        responses = [
            client.post(
                "/api/v1/auth/login",
                json={"phone": payload["phone"], "password": "incorrect-password"},
            )
            for _ in range(5)
        ]
        limited = client.post(
            "/api/v1/auth/login",
            json={"phone": payload["phone"], "password": payload["password"]},
        )
    assert all(response.status_code == 401 for response in responses)
    assert limited.status_code == 429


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


def test_public_procedures_hide_unpublished_entries():
    with TestSession.begin() as db:
        db.add_all(
            [
                Procedure(
                    slug="published-example",
                    title="Démarche publiée",
                    sources="https://example.com/source",
                    is_published=True,
                ),
                Procedure(slug="draft-example", title="Brouillon", is_published=False),
            ]
        )
    with TestClient(app) as client:
        response = client.get("/api/v1/procedures")
    assert response.status_code == 200
    assert [item["slug"] for item in response.json()] == ["published-example"]


def test_citizens_only_see_their_own_requests():
    citizen_a, token_a = stored_user(Role.citizen)
    citizen_b, _ = stored_user(Role.citizen)
    request_a = stored_request(citizen_a, None, RequestStatus.submitted)
    stored_request(citizen_b, None, RequestStatus.submitted)
    with TestClient(app) as client:
        response = client.get("/api/v1/requests", headers={"Authorization": f"Bearer {token_a}"})
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [request_a]


def test_quote_needs_diagnosis_and_decision_is_recorded():
    citizen_id, citizen_token = stored_user(Role.citizen)
    technician_id, technician_token = stored_user(Role.technician)
    request_id = stored_request(citizen_id, technician_id, RequestStatus.diagnosed)
    valid_until = datetime.now(UTC) + timedelta(days=2)
    with TestClient(app) as client:
        quote = client.post(
            f"/api/v1/requests/{request_id}/quotes",
            headers={"Authorization": f"Bearer {technician_token}"},
            json={
                "amount_xof": 15000,
                "diagnosis": "Le disque de stockage est défaillant.",
                "justification": "Remplacement et tests sont requis.",
                "valid_until": valid_until.isoformat(),
            },
        )
        decision = client.post(
            f"/api/v1/quotes/{quote.json()['id']}/decision?decision=accepted",
            headers={"Authorization": f"Bearer {citizen_token}"},
        )
        events = client.get(
            f"/api/v1/requests/{request_id}/events",
            headers={"Authorization": f"Bearer {citizen_token}"},
        )
    assert quote.status_code == 201
    assert decision.status_code == 200
    assert decision.json()["decision"] == "accepted"
    assert events.json()[-1]["note"] == "Devis accepted"


def test_confirmed_appointments_cannot_overlap_for_technician():
    citizen_id, citizen_token = stored_user(Role.citizen)
    technician_id, technician_token = stored_user(Role.technician)
    request_id = stored_request(citizen_id, technician_id, RequestStatus.assigned)
    first_start = datetime.now(UTC) + timedelta(days=3)
    second_start = first_start + timedelta(minutes=30)
    headers_citizen = {"Authorization": f"Bearer {citizen_token}"}
    headers_technician = {"Authorization": f"Bearer {technician_token}"}
    with TestClient(app) as client:
        first = client.post(
            f"/api/v1/requests/{request_id}/appointments",
            headers=headers_citizen,
            json={
                "starts_at": first_start.isoformat(),
                "ends_at": (first_start + timedelta(hours=1)).isoformat(),
                "mode": "remote",
            },
        )
        second = client.post(
            f"/api/v1/requests/{request_id}/appointments",
            headers=headers_citizen,
            json={
                "starts_at": second_start.isoformat(),
                "ends_at": (second_start + timedelta(hours=1)).isoformat(),
                "mode": "remote",
            },
        )
        first_confirmed = client.patch(
            f"/api/v1/appointments/{first.json()['id']}/confirm", headers=headers_technician
        )
        conflict = client.patch(
            f"/api/v1/appointments/{second.json()['id']}/confirm", headers=headers_technician
        )
    assert first.status_code == 201
    assert second.status_code == 201
    assert first_confirmed.status_code == 200
    assert conflict.status_code == 409
