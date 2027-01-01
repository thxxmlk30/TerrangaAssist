from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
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


def test_duplicate_email_is_rejected():
    payload = citizen_payload()
    with TestClient(app) as client:
        assert client.post("/api/v1/auth/register", json=payload).status_code == 201
        duplicate = {**citizen_payload(), "email": payload["email"]}
        response = client.post("/api/v1/auth/register", json=duplicate)
    assert response.status_code == 409


def test_disabled_user_cannot_log_in():
    payload = citizen_payload()
    with TestClient(app) as client:
        registered = client.post("/api/v1/auth/register", json=payload).json()
        with TestSession.begin() as db:
            db.get(User, registered["id"]).is_active = False
        response = client.post(
            "/api/v1/auth/login", json={"phone": payload["phone"], "password": payload["password"]}
        )
    assert response.status_code == 401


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
        changed_role = client.patch(
            "/api/v1/users/me",
            headers={"Authorization": f"Bearer {token}"},
            json={"role": "admin", "full_name": "Awa Updated"},
        )
        denied = client.get("/api/v1/admin/users", headers={"Authorization": f"Bearer {token}"})
    assert login.status_code == 200
    assert profile.status_code == 200
    assert changed_role.status_code == 200
    assert changed_role.json()["role"] == "citizen"
    assert denied.status_code == 403
    assert "password" not in login.text.lower()
    assert "password_hash" not in profile.text.lower()
    assert "refresh" not in login.json()


def test_invalid_expired_and_missing_access_tokens_are_rejected():
    user_id, _ = stored_user(Role.citizen)
    expired = jwt.encode(
        {
            "sub": str(user_id),
            "iat": datetime.now(UTC) - timedelta(hours=2),
            "exp": datetime.now(UTC) - timedelta(hours=1),
            "iss": "teranga-assist",
            "aud": "teranga-assist-web",
        },
        settings.jwt_secret_key,
        algorithm="HS256",
    )
    with TestClient(app) as client:
        missing = client.get("/api/v1/users/me")
        malformed = client.get("/api/v1/users/me", headers={"Authorization": "Bearer not-a-jwt"})
        expired_response = client.get(
            "/api/v1/users/me", headers={"Authorization": f"Bearer {expired}"}
        )
    assert missing.status_code == malformed.status_code == expired_response.status_code == 401


def test_logout_revokes_refresh_session_without_access_token():
    payload = citizen_payload()
    with TestClient(app) as client:
        client.post("/api/v1/auth/register", json=payload)
        client.post(
            "/api/v1/auth/login", json={"phone": payload["phone"], "password": payload["password"]}
        )
        refresh = client.cookies.get("teranga_refresh")
        logout = client.post("/api/v1/auth/logout", headers={"Origin": "http://testserver"})
        client.cookies.set("teranga_refresh", refresh, path="/api/v1/auth")
        reuse = client.post("/api/v1/auth/refresh", headers={"Origin": "http://testserver"})
    assert logout.status_code == 204
    assert reuse.status_code == 401


def test_refresh_token_rotation_and_reuse_rejection():
    payload = citizen_payload()
    with TestClient(app) as client:
        client.post("/api/v1/auth/register", json=payload)
        client.post(
            "/api/v1/auth/login", json={"phone": payload["phone"], "password": payload["password"]}
        )
        refresh = client.cookies.get("teranga_refresh")
        rotated = client.post("/api/v1/auth/refresh", headers={"Origin": "http://testserver"})
        replacement = client.cookies.get("teranga_refresh")
        client.cookies.set("teranga_refresh", refresh, path="/api/v1/auth")
        reused = client.post("/api/v1/auth/refresh", headers={"Origin": "http://testserver"})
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


def test_voice_guide_audio_reference_must_be_safe():
    _admin_id, admin_token = stored_user(Role.admin)
    with TestClient(app) as client:
        safe = client.post(
            "/api/v1/voice-guides",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"title": "Guide test", "language": "wo", "audio_path": "/audio/guide.ogg"},
        )
        unsafe = client.post(
            "/api/v1/voice-guides",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"title": "Guide bad", "language": "wo", "audio_path": "javascript:alert(1)"},
        )
        public = client.get("/api/v1/voice-guides")
    assert safe.status_code == 201
    assert unsafe.status_code == 422
    assert len(public.json()) == 0


def test_citizens_only_see_their_own_requests():
    citizen_a, token_a = stored_user(Role.citizen)
    citizen_b, _ = stored_user(Role.citizen)
    request_a = stored_request(citizen_a, None, RequestStatus.submitted)
    stored_request(citizen_b, None, RequestStatus.submitted)
    with TestClient(app) as client:
        response = client.get("/api/v1/requests", headers={"Authorization": f"Bearer {token_a}"})
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [request_a]


def test_technicians_only_see_assigned_requests_and_citizens_do_not_see_private_notes():
    citizen_id, citizen_token = stored_user(Role.citizen)
    technician_id, technician_token = stored_user(Role.technician)
    other_technician_id, other_technician_token = stored_user(Role.technician)
    request_id = stored_request(citizen_id, technician_id, RequestStatus.assigned)
    other_request_id = stored_request(citizen_id, other_technician_id, RequestStatus.assigned)
    with TestSession.begin() as db:
        from app.models import RequestEvent

        db.add(
            RequestEvent(
                request_id=request_id,
                actor_id=technician_id,
                status="assigned",
                note="internal note",
                is_public=False,
            )
        )
    with TestClient(app) as client:
        technician_requests = client.get(
            "/api/v1/requests", headers={"Authorization": f"Bearer {technician_token}"}
        )
        other_requests = client.get(
            "/api/v1/requests", headers={"Authorization": f"Bearer {other_technician_token}"}
        )
        events = client.get(
            f"/api/v1/requests/{request_id}/events",
            headers={"Authorization": f"Bearer {citizen_token}"},
        )
        leaked = client.get(
            f"/api/v1/requests/{request_id}/events",
            headers={"Authorization": f"Bearer {technician_token}"},
        )
    assert [item["id"] for item in technician_requests.json()] == [request_id]
    assert [item["id"] for item in other_requests.json()] == [other_request_id]
    assert all(event["note"] != "internal note" for event in events.json())
    assert any(event["note"] == "internal note" for event in leaked.json())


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


def test_citizen_cannot_decide_another_citizens_quote():
    owner_id, _ = stored_user(Role.citizen)
    _stranger_id, stranger_token = stored_user(Role.citizen)
    technician_id, technician_token = stored_user(Role.technician)
    request_id = stored_request(owner_id, technician_id, RequestStatus.diagnosed)
    with TestSession.begin() as db:
        from app.models import Quote

        quote = Quote(
            request_id=request_id,
            amount_xof=5000,
            diagnosis="Diagnostic conforme.",
            justification="Pièce requise.",
            valid_until=datetime.now(UTC) + timedelta(days=1),
        )
        db.add(quote)
        db.flush()
        quote_id = quote.id
    with TestClient(app) as client:
        decision = client.post(
            f"/api/v1/quotes/{quote_id}/decision?decision=accepted",
            headers={"Authorization": f"Bearer {stranger_token}"},
        )
        technician_decision = client.post(
            f"/api/v1/quotes/{quote_id}/decision?decision=accepted",
            headers={"Authorization": f"Bearer {technician_token}"},
        )
    assert decision.status_code == 404
    assert technician_decision.status_code == 403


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
