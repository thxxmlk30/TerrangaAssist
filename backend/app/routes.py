import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordBearer
from pwdlib import PasswordHash
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db import get_db
from app.models import (
    Appointment,
    AppointmentEvent,
    LoginAttempt,
    Procedure,
    Quote,
    RefreshSession,
    RequestEvent,
    RequestStatus,
    Role,
    SupportRequest,
    User,
    VoiceGuide,
)

router = APIRouter()
oauth2 = OAuth2PasswordBearer(tokenUrl=f"{settings.api_v1_prefix}/auth/login")
password_hash = PasswordHash.recommended()
Db = Annotated[Session, Depends(get_db)]


class RegisterInput(BaseModel):
    full_name: str = Field(min_length=2, max_length=160)
    phone: str = Field(min_length=6, max_length=32)
    email: EmailStr | None = None
    password: str = Field(min_length=10, max_length=128)


class LoginInput(BaseModel):
    phone: str
    password: str


class ProfileInput(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=160)
    phone: str | None = Field(default=None, min_length=6, max_length=32)
    email: EmailStr | None = None


class RequestInput(BaseModel):
    description: str = Field(min_length=10, max_length=10000)
    equipment_type: str = Field(min_length=2, max_length=100)
    brand_model: str | None = Field(default=None, max_length=160)
    service_type: str = Field(
        pattern="^(maintenance|repair|part_replacement|software_installation|diagnosis)$"
    )
    intervention_mode: str = Field(pattern="^(remote|onsite)$")


class QuoteInput(BaseModel):
    amount_xof: int = Field(ge=0, le=100_000_000)
    diagnosis: str = Field(min_length=4, max_length=5000)
    justification: str = Field(min_length=4, max_length=5000)
    valid_until: datetime


class AppointmentInput(BaseModel):
    starts_at: datetime
    ends_at: datetime
    mode: str = Field(pattern="^(remote|onsite)$")


class ProcedureInput(BaseModel):
    slug: str = Field(pattern="^[a-z0-9-]{3,100}$")
    title: str = Field(min_length=3, max_length=200)
    description: str = ""
    process: str = ""
    authority: str = ""
    steps: str = ""
    required_documents: str = ""
    sources: str = ""
    useful_links: str = ""
    last_verified_at: datetime | None = None
    is_published: bool = False


class VoiceGuideInput(BaseModel):
    title: str = Field(min_length=3, max_length=180)
    language: str = Field(min_length=2, max_length=30)
    description: str = ""
    audio_path: str = Field(min_length=1, max_length=500)
    is_active: bool = False

    @field_validator("audio_path")
    @classmethod
    def validate_audio_reference(cls, value: str) -> str:
        value = value.strip()
        if value.startswith("https://"):
            return value
        if value.startswith("/") and not value.startswith("//") and ".." not in value.split("/"):
            return value
        raise ValueError("La référence audio doit être un chemin local ou une URL HTTPS")


class StatusInput(BaseModel):
    status: RequestStatus
    note: str = Field(default="", max_length=2000)
    is_public: bool = False


class ActivationInput(BaseModel):
    is_active: bool


class UserOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    full_name: str
    email: str | None
    phone: str
    role: Role
    is_active: bool


def current_user(token: Annotated[str, Depends(oauth2)], db: Db) -> User:
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=["HS256"],
            audience="teranga-assist-web",
            issuer="teranga-assist",
        )
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=401,
            detail="Jeton invalide ou expiré",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="Compte indisponible")
    return user


def require_roles(*roles: Role):
    def check(user: Annotated[User, Depends(current_user)]) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Permission insuffisante")
        return user

    return check


def issue_access_token(user: User) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user.id),
            "iat": now,
            "exp": now + timedelta(minutes=settings.jwt_access_token_expire_minutes),
            "iss": "teranga-assist",
            "aud": "teranga-assist-web",
        },
        settings.jwt_secret_key,
        algorithm="HS256",
    )


def set_refresh_cookie(response: Response, value: str, max_age: int) -> None:
    response.set_cookie(
        "teranga_refresh",
        value,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path=f"{settings.api_v1_prefix}/auth",
    )


def verify_cookie_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    allowed = {item.rstrip("/") for item in settings.cors_origins}
    same_origin = str(request.base_url).rstrip("/")
    if origin is None or origin.rstrip("/") not in allowed | {same_origin}:
        raise HTTPException(status_code=403, detail="Origine de requête non autorisée")


@router.post(
    "/auth/register", response_model=UserOutput, status_code=201, tags=["authentification"]
)
def register(data: RegisterInput, db: Db):
    user = User(
        full_name=data.full_name,
        phone=data.phone,
        email=str(data.email) if data.email else None,
        password_hash=password_hash.hash(data.password),
        role=Role.citizen,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Téléphone ou e-mail déjà utilisé") from exc
    db.refresh(user)
    return user


@router.post("/auth/login", tags=["authentification"])
def login(data: LoginInput, response: Response, db: Db):
    now = datetime.now(UTC)
    subject_hash = hashlib.sha256(data.phone.strip().casefold().encode()).hexdigest()
    attempt = db.scalar(
        select(LoginAttempt).where(LoginAttempt.subject_hash == subject_hash).with_for_update()
    )
    if attempt is not None and attempt.locked_until is not None:
        locked_until = attempt.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=UTC)
        if locked_until > now:
            raise HTTPException(status_code=429, detail="Trop de tentatives. Réessayez plus tard.")

    user = db.scalar(select(User).where(User.phone == data.phone))
    if (
        user is None
        or not user.is_active
        or not password_hash.verify(data.password, user.password_hash)
    ):
        if attempt is None:
            attempt = LoginAttempt(
                subject_hash=subject_hash, failed_attempts=0, window_started_at=now
            )
            db.add(attempt)
        window_started_at = attempt.window_started_at
        if window_started_at.tzinfo is None:
            window_started_at = window_started_at.replace(tzinfo=UTC)
        if now - window_started_at > timedelta(minutes=15):
            attempt.failed_attempts = 0
            attempt.window_started_at = now
            attempt.locked_until = None
        attempt.failed_attempts += 1
        if attempt.failed_attempts >= 5:
            attempt.locked_until = now + timedelta(minutes=15)
        db.commit()
        raise HTTPException(status_code=401, detail="Identifiants incorrects")
    if attempt is not None:
        db.delete(attempt)
    refresh = secrets.token_urlsafe(48)
    db.add(
        RefreshSession(
            user_id=user.id,
            token_hash=hashlib.sha256(refresh.encode()).hexdigest(),
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    db.commit()
    set_refresh_cookie(response, refresh, settings.refresh_token_expire_days * 86400)
    return {
        "access_token": issue_access_token(user),
        "token_type": "bearer",
        "expires_in": settings.jwt_access_token_expire_minutes * 60,
    }


@router.post("/auth/refresh", tags=["authentification"])
def refresh_session(
    request: Request,
    response: Response,
    db: Db,
    raw: Annotated[str | None, Cookie(alias="teranga_refresh")] = None,
):
    verify_cookie_origin(request)
    raw = raw or ""
    digest = hashlib.sha256(raw.encode()).hexdigest()
    session = db.scalar(
        select(RefreshSession).where(RefreshSession.token_hash == digest).with_for_update()
    )
    now = datetime.now(UTC)
    expires_at = session.expires_at if session is not None else now
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if session is None or session.revoked_at is not None or expires_at <= now:
        raise HTTPException(status_code=401, detail="Session de renouvellement invalide")
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        session.revoked_at = now
        db.commit()
        raise HTTPException(status_code=401, detail="Compte indisponible")
    session.revoked_at = now
    replacement = secrets.token_urlsafe(48)
    db.add(
        RefreshSession(
            user_id=user.id,
            token_hash=hashlib.sha256(replacement.encode()).hexdigest(),
            expires_at=now + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    db.commit()
    set_refresh_cookie(response, replacement, settings.refresh_token_expire_days * 86400)
    return {
        "access_token": issue_access_token(user),
        "token_type": "bearer",
        "expires_in": settings.jwt_access_token_expire_minutes * 60,
    }


@router.post("/auth/logout", status_code=204, tags=["authentification"])
def logout(
    request: Request,
    response: Response,
    db: Db,
    raw: Annotated[str | None, Cookie(alias="teranga_refresh")] = None,
):
    verify_cookie_origin(request)
    raw = raw or ""
    session = db.scalar(
        select(RefreshSession).where(
            RefreshSession.token_hash == hashlib.sha256(raw.encode()).hexdigest(),
        )
    )
    if session and session.revoked_at is None:
        session.revoked_at = datetime.now(UTC)
        db.commit()
    response.delete_cookie(
        "teranga_refresh",
        path=f"{settings.api_v1_prefix}/auth",
        secure=settings.cookie_secure,
        httponly=True,
        samesite=settings.cookie_samesite,
    )


@router.get("/users/me", response_model=UserOutput, tags=["utilisateurs"])
def me(user: Annotated[User, Depends(current_user)]):
    return user


@router.patch("/users/me", response_model=UserOutput, tags=["utilisateurs"])
def update_me(data: ProfileInput, db: Db, user: Annotated[User, Depends(current_user)]):
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(user, field, str(value) if field == "email" and value is not None else value)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Téléphone ou e-mail déjà utilisé") from exc
    db.refresh(user)
    return user


@router.get("/admin/users", response_model=list[UserOutput], tags=["administration"])
def admin_users(db: Db, _: Annotated[User, Depends(require_roles(Role.admin))]):
    return db.scalars(select(User).order_by(User.id)).all()


@router.patch("/admin/users/{user_id}/role", response_model=UserOutput, tags=["administration"])
def update_user_role(
    user_id: int, role: Role, db: Db, _: Annotated[User, Depends(require_roles(Role.admin))]
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")
    if user.role == Role.admin and role != Role.admin and user.is_active:
        active_admin_ids = db.scalars(
            select(User.id)
            .where(User.role == Role.admin, User.is_active.is_(True))
            .with_for_update()
        ).all()
        if len(active_admin_ids) <= 1:
            raise HTTPException(
                status_code=409, detail="Impossible de retirer le dernier administrateur actif"
            )
    user.role = role
    db.commit()
    db.refresh(user)
    return user


@router.patch(
    "/admin/users/{user_id}/activation", response_model=UserOutput, tags=["administration"]
)
def set_user_activation(
    user_id: int,
    data: ActivationInput,
    db: Db,
    _: Annotated[User, Depends(require_roles(Role.admin))],
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="Utilisateur introuvable")
    if user.is_active and not data.is_active and user.role == Role.admin:
        active_admin_ids = db.scalars(
            select(User.id)
            .where(User.role == Role.admin, User.is_active.is_(True))
            .with_for_update()
        ).all()
        if len(active_admin_ids) <= 1:
            raise HTTPException(
                status_code=409, detail="Impossible de désactiver le dernier administrateur actif"
            )
    user.is_active = data.is_active
    db.commit()
    db.refresh(user)
    return user


@router.get("/procedures", tags=["démarches"])
def list_procedures(db: Db):
    return db.scalars(select(Procedure).where(Procedure.is_published.is_(True))).all()


@router.post("/procedures", status_code=201, tags=["démarches"])
def create_procedure(
    data: ProcedureInput, db: Db, _: Annotated[User, Depends(require_roles(Role.admin))]
):
    if data.is_published and (not data.sources.strip() or data.last_verified_at is None):
        raise HTTPException(
            status_code=422,
            detail="Une démarche publiée exige une source et une date de vérification",
        )
    procedure = Procedure(**data.model_dump())
    db.add(procedure)
    db.commit()
    db.refresh(procedure)
    return procedure


@router.put("/procedures/{procedure_id}", tags=["démarches"])
def update_procedure(
    procedure_id: int,
    data: ProcedureInput,
    db: Db,
    _: Annotated[User, Depends(require_roles(Role.admin))],
):
    procedure = db.get(Procedure, procedure_id)
    if procedure is None:
        raise HTTPException(status_code=404, detail="Démarche introuvable")
    if data.is_published and (not data.sources.strip() or data.last_verified_at is None):
        raise HTTPException(
            status_code=422,
            detail="Une dÃ©marche publiÃ©e exige une source et une date de vÃ©rification",
        )
    for field, value in data.model_dump().items():
        setattr(procedure, field, value)
    db.commit()
    db.refresh(procedure)
    return procedure


@router.post("/requests", status_code=201, tags=["assistance"])
def create_request(
    data: RequestInput, db: Db, user: Annotated[User, Depends(require_roles(Role.citizen))]
):
    item = SupportRequest(citizen_id=user.id, **data.model_dump())
    db.add(item)
    db.flush()
    db.add(
        RequestEvent(
            request_id=item.id,
            actor_id=user.id,
            status=RequestStatus.submitted.value,
            note="Demande créée",
        )
    )
    db.commit()
    db.refresh(item)
    return item


@router.get("/requests", tags=["assistance"])
def list_requests(db: Db, user: Annotated[User, Depends(current_user)]):
    query = select(SupportRequest)
    if user.role == Role.citizen:
        query = query.where(SupportRequest.citizen_id == user.id)
    elif user.role == Role.technician:
        query = query.where(SupportRequest.technician_id == user.id)
    return db.scalars(query.order_by(SupportRequest.created_at.desc())).all()


@router.get("/requests/{request_id}/events", tags=["assistance"])
def request_events(request_id: int, db: Db, user: Annotated[User, Depends(current_user)]):
    authorized_request(db, request_id, user)
    query = select(RequestEvent).where(RequestEvent.request_id == request_id)
    if user.role == Role.citizen:
        query = query.where(RequestEvent.is_public.is_(True))
    return db.scalars(query.order_by(RequestEvent.created_at)).all()


@router.patch("/requests/{request_id}/status", tags=["assistance"])
def update_request_status(
    request_id: int, data: StatusInput, db: Db, user: Annotated[User, Depends(current_user)]
):
    item = authorized_request(db, request_id, user)
    if user.role == Role.citizen or (
        user.role == Role.technician and item.technician_id != user.id
    ):
        raise HTTPException(status_code=403, detail="Permission insuffisante")
    allowed = {
        RequestStatus.assigned: {RequestStatus.diagnosed},
        RequestStatus.diagnosed: {RequestStatus.quoted},
        RequestStatus.quoted: {RequestStatus.scheduled, RequestStatus.diagnosed},
        RequestStatus.scheduled: {RequestStatus.in_progress},
        RequestStatus.in_progress: {RequestStatus.resolved},
        RequestStatus.resolved: {RequestStatus.closed},
    }
    if data.status not in allowed.get(item.status, set()):
        raise HTTPException(status_code=409, detail="Transition de statut invalide")
    item.status = data.status
    db.add(
        RequestEvent(
            request_id=item.id,
            actor_id=user.id,
            status=data.status.value,
            note=data.note,
            is_public=data.is_public,
        )
    )
    db.commit()
    return item


def authorized_request(db: Session, request_id: int, user: User) -> SupportRequest:
    item = db.get(SupportRequest, request_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Demande introuvable")
    if user.role == Role.citizen and item.citizen_id != user.id:
        raise HTTPException(status_code=404, detail="Demande introuvable")
    if user.role == Role.technician and item.technician_id != user.id:
        raise HTTPException(status_code=404, detail="Demande introuvable")
    return item


@router.patch("/requests/{request_id}/assign/{technician_id}", tags=["assistance"])
def assign_request(
    request_id: int,
    technician_id: int,
    db: Db,
    admin: Annotated[User, Depends(require_roles(Role.admin))],
):
    item = db.get(SupportRequest, request_id)
    technician = db.get(User, technician_id)
    if (
        item is None
        or technician is None
        or technician.role != Role.technician
        or not technician.is_active
    ):
        raise HTTPException(status_code=404, detail="Demande ou technicien introuvable")
    item.technician_id = technician.id
    item.status = RequestStatus.assigned
    db.add(
        RequestEvent(
            request_id=item.id,
            actor_id=admin.id,
            status=item.status.value,
            note="Demande attribuée",
        )
    )
    db.commit()
    return item


@router.post("/requests/{request_id}/quotes", status_code=201, tags=["devis"])
def create_quote(
    request_id: int, data: QuoteInput, db: Db, user: Annotated[User, Depends(current_user)]
):
    item = authorized_request(db, request_id, user)
    if user.role not in (Role.admin, Role.technician) or (
        user.role == Role.technician and item.technician_id != user.id
    ):
        raise HTTPException(
            status_code=403,
            detail="Seul le technicien attribué ou un administrateur peut créer un devis",
        )
    if data.valid_until.tzinfo is None or data.valid_until <= datetime.now(UTC):
        raise HTTPException(status_code=422, detail="La validité du devis doit être future")
    if item.status not in {RequestStatus.diagnosed, RequestStatus.quoted}:
        raise HTTPException(
            status_code=409, detail="Le diagnostic doit être terminé avant le devis"
        )
    pending = db.scalar(
        select(Quote.id).where(Quote.request_id == request_id, Quote.decision == "pending")
    )
    if pending is not None:
        raise HTTPException(status_code=409, detail="Un devis est déjà en attente de décision")
    quote = Quote(request_id=request_id, **data.model_dump())
    item.status = RequestStatus.quoted
    db.add(quote)
    db.add(
        RequestEvent(
            request_id=request_id, actor_id=user.id, status=item.status.value, note="Devis transmis"
        )
    )
    db.commit()
    db.refresh(quote)
    return quote


@router.post("/quotes/{quote_id}/decision", tags=["devis"])
def decide_quote(
    quote_id: int,
    decision: str,
    db: Db,
    user: Annotated[User, Depends(require_roles(Role.citizen))],
):
    quote = db.get(Quote, quote_id)
    if quote is None:
        raise HTTPException(status_code=404, detail="Devis introuvable")
    item = authorized_request(db, quote.request_id, user)
    if item.citizen_id != user.id:
        raise HTTPException(status_code=404, detail="Devis introuvable")
    if decision not in {"accepted", "rejected"} or quote.decision != "pending":
        raise HTTPException(status_code=409, detail="Décision invalide ou déjà enregistrée")
    valid_until = quote.valid_until
    if valid_until.tzinfo is None:
        valid_until = valid_until.replace(tzinfo=UTC)
    if valid_until <= datetime.now(UTC):
        raise HTTPException(status_code=409, detail="La validité du devis est dépassée")
    quote.decision = decision
    quote.decided_at = datetime.now(UTC)
    db.add(
        RequestEvent(
            request_id=item.id,
            actor_id=user.id,
            status=item.status.value,
            note=f"Devis {decision}",
        )
    )
    db.commit()
    return quote


@router.post("/requests/{request_id}/appointments", status_code=201, tags=["rendez-vous"])
def propose_appointment(
    request_id: int,
    data: AppointmentInput,
    db: Db,
    user: Annotated[User, Depends(require_roles(Role.citizen))],
):
    item = authorized_request(db, request_id, user)
    if item.status in {RequestStatus.resolved, RequestStatus.closed}:
        raise HTTPException(status_code=409, detail="La demande est terminée")
    starts, ends = data.starts_at, data.ends_at
    now = datetime.now(UTC)
    if starts.tzinfo is None or ends.tzinfo is None or starts <= now or ends <= starts:
        raise HTTPException(
            status_code=422, detail="Fournissez des dates futures cohérentes avec fuseau horaire"
        )
    appointment = Appointment(
        request_id=item.id,
        citizen_id=user.id,
        technician_id=item.technician_id,
        starts_at=starts,
        ends_at=ends,
        mode=data.mode,
    )
    db.add(appointment)
    db.flush()
    db.add(
        AppointmentEvent(
            appointment_id=appointment.id,
            actor_id=user.id,
            status=appointment.status,
            note="Créneau proposé par le citoyen",
        )
    )
    db.commit()
    db.refresh(appointment)
    return appointment


@router.patch("/appointments/{appointment_id}/confirm", tags=["rendez-vous"])
def confirm_appointment(appointment_id: int, db: Db, user: Annotated[User, Depends(current_user)]):
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise HTTPException(status_code=404, detail="Rendez-vous introuvable")
    if user.role != Role.admin and not (
        user.role == Role.technician and user.id == appointment.technician_id
    ):
        raise HTTPException(status_code=403, detail="Permission insuffisante")
    if appointment.status != "proposed":
        raise HTTPException(status_code=409, detail="Le rendez-vous n’est plus en attente")
    if appointment.technician_id is None:
        raise HTTPException(status_code=409, detail="Attribuez un technicien avant confirmation")
    # Serialize confirmations per technician, including the empty-conflict case.
    db.scalar(select(User.id).where(User.id == appointment.technician_id).with_for_update())
    if appointment.technician_id is not None:
        conflict = db.scalar(
            select(Appointment.id)
            .where(
                Appointment.technician_id == appointment.technician_id,
                Appointment.status == "confirmed",
                Appointment.starts_at < appointment.ends_at,
                Appointment.ends_at > appointment.starts_at,
            )
            .with_for_update()
        )
        if conflict:
            raise HTTPException(
                status_code=409, detail="Le technicien a déjà un rendez-vous sur ce créneau"
            )
    appointment.status = "confirmed"
    db.add(
        AppointmentEvent(
            appointment_id=appointment.id,
            actor_id=user.id,
            status=appointment.status,
            note="Créneau confirmé",
        )
    )
    db.commit()
    return appointment


@router.patch("/appointments/{appointment_id}/reject", tags=["rendez-vous"])
def reject_appointment(appointment_id: int, db: Db, user: Annotated[User, Depends(current_user)]):
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise HTTPException(status_code=404, detail="Rendez-vous introuvable")
    if user.role != Role.admin and not (
        user.role == Role.technician and user.id == appointment.technician_id
    ):
        raise HTTPException(status_code=403, detail="Permission insuffisante")
    if appointment.status != "proposed":
        raise HTTPException(status_code=409, detail="Le rendez-vous n’est plus en attente")
    appointment.status = "rejected"
    db.add(
        AppointmentEvent(
            appointment_id=appointment.id,
            actor_id=user.id,
            status="rejected",
            note="Créneau refusé",
        )
    )
    db.commit()
    return appointment


@router.patch("/appointments/{appointment_id}/cancel", tags=["rendez-vous"])
def cancel_appointment(appointment_id: int, db: Db, user: Annotated[User, Depends(current_user)]):
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise HTTPException(status_code=404, detail="Rendez-vous introuvable")
    allowed = (
        user.role == Role.admin
        or user.id == appointment.citizen_id
        or (user.role == Role.technician and user.id == appointment.technician_id)
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Permission insuffisante")
    if appointment.status not in {"proposed", "confirmed"}:
        raise HTTPException(status_code=409, detail="Rendez-vous déjà terminé")
    appointment.status = "cancelled"
    db.add(
        AppointmentEvent(
            appointment_id=appointment.id,
            actor_id=user.id,
            status=appointment.status,
            note="Rendez-vous annulé",
        )
    )
    db.commit()
    return appointment


@router.get("/appointments/{appointment_id}/events", tags=["rendez-vous"])
def appointment_events(
    appointment_id: int,
    db: Db,
    user: Annotated[User, Depends(current_user)],
):
    appointment = db.get(Appointment, appointment_id)
    if appointment is None:
        raise HTTPException(status_code=404, detail="Rendez-vous introuvable")
    allowed = (
        user.role == Role.admin
        or user.id == appointment.citizen_id
        or (user.role == Role.technician and user.id == appointment.technician_id)
    )
    if not allowed:
        raise HTTPException(status_code=404, detail="Rendez-vous introuvable")
    return db.scalars(
        select(AppointmentEvent)
        .where(AppointmentEvent.appointment_id == appointment_id)
        .order_by(AppointmentEvent.created_at)
    ).all()


@router.get("/voice-guides", tags=["guides vocaux"])
def list_voice_guides(db: Db):
    return db.scalars(select(VoiceGuide).where(VoiceGuide.is_active.is_(True))).all()


@router.post("/voice-guides", status_code=201, tags=["guides vocaux"])
def create_voice_guide(
    data: VoiceGuideInput, db: Db, _: Annotated[User, Depends(require_roles(Role.admin))]
):
    guide = VoiceGuide(**data.model_dump())
    db.add(guide)
    db.commit()
    db.refresh(guide)
    return guide


@router.put("/voice-guides/{guide_id}", tags=["guides vocaux"])
def update_voice_guide(
    guide_id: int,
    data: VoiceGuideInput,
    db: Db,
    _: Annotated[User, Depends(require_roles(Role.admin))],
):
    guide = db.get(VoiceGuide, guide_id)
    if guide is None:
        raise HTTPException(status_code=404, detail="Guide vocal introuvable")
    for field, value in data.model_dump().items():
        setattr(guide, field, value)
    db.commit()
    db.refresh(guide)
    return guide
