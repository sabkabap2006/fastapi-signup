"""Firebase Auth endpoints (public config, __session cookie exchange, /me, logout)."""

from typing import Any

from fastapi import APIRouter, Depends, Query, Response

from app.core.config import Settings, get_settings
from app.core.firebase import get_firestore_db
from app.core.security import (
    create_firebase_session_cookie,
    get_optional_user,
    sync_firebase_role_claim_sync,
    verify_firebase_id_token,
)
from app.models.schemas import (
    AuthSessionResponse,
    AuthUser,
    FirebaseSessionLoginRequest,
    FirebaseWebConfig,
    PublicAuthConfigResponse,
)
from app.services import events as event_service
from app.services import registrations as registration_service

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.get("/config", response_model=PublicAuthConfigResponse)
def get_public_auth_config(
    settings: Settings = Depends(get_settings),
) -> PublicAuthConfigResponse:
    """Return public Firebase Web SDK config & event metadata for bootstrapping the SPA."""
    return PublicAuthConfigResponse(
        event_name=settings.event_name,
        firebase_web_configured=settings.firebase_web_configured,
        firebase=FirebaseWebConfig(
            apiKey=settings.firebase_api_key,
            authDomain=settings.firebase_auth_domain,
            projectId=settings.firebase_project_id,
            storageBucket=settings.firebase_storage_bucket,
            messagingSenderId=settings.firebase_messaging_sender_id,
            appId=settings.firebase_app_id,
        ),
        allowed_email_domains=sorted(settings.allowed_domain_set),
    )


@router.post("/session", response_model=AuthSessionResponse)
async def create_session(
    payload: FirebaseSessionLoginRequest,
    response: Response,
    event_id: str = Query(default=event_service.DEFAULT_EVENT_ID),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Exchange a Firebase ID token for a Firebase Hosting-compatible __session cookie."""
    user = await verify_firebase_id_token(payload.id_token, settings)
    sync_firebase_role_claim_sync(user, None, settings)
    session_cookie = await create_firebase_session_cookie(payload.id_token, settings)

    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_cookie,
        max_age=settings.session_max_age_seconds,
        httponly=True,
        secure=settings.session_https_only or settings.environment == "production",
        samesite=settings.session_same_site,
        path="/",
    )

    registration = registration_service.get_registration_for_user(
        db, user, settings, event_id=event_id
    )
    notifications = registration_service.get_user_notifications(db, user.uid, event_id=event_id)
    return AuthSessionResponse(
        authenticated=True,
        user=user,
        registration=registration,
        notifications=notifications,
    )


@router.get("/me", response_model=AuthSessionResponse)
def get_session_state(
    event_id: str = Query(default=event_service.DEFAULT_EVENT_ID),
    user: AuthUser | None = Depends(get_optional_user),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    """Return current Firebase user, role flags, notifications, and existing Digital Pass."""
    if user is None:
        return AuthSessionResponse(authenticated=False, user=None, registration=None)

    registration = registration_service.get_registration_for_user(
        db, user, settings, event_id=event_id
    )
    notifications = registration_service.get_user_notifications(db, user.uid, event_id=event_id)
    return AuthSessionResponse(
        authenticated=True,
        user=user,
        registration=registration,
        notifications=notifications,
    )


@router.post("/logout")
def logout(
    response: Response,
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    """Clear the Firebase __session cookie."""
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        secure=settings.session_https_only or settings.environment == "production",
        samesite=settings.session_same_site,
    )
    return {"ok": True}
