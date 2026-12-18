"""Firebase Auth verification (Bearer ID token & __session cookie), custom claims sync, and RBAC."""

from datetime import timedelta
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from firebase_admin import auth as firebase_auth
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings, get_settings
from app.core.firebase import ensure_firebase_app
from app.models.enums import UserRole
from app.models.schemas import AuthUser

bearer_scheme = HTTPBearer(auto_error=False)


def resolve_user_role(email: str, claims: dict[str, Any], settings: Settings) -> UserRole:
    """Resolve effective role from server config + Firebase custom claims."""
    normalized = email.strip().lower()
    if normalized in settings.admin_email_set or claims.get("role") == UserRole.ADMIN.value:
        return UserRole.ADMIN
    if normalized in settings.organizer_email_set or claims.get("role") == UserRole.ORGANIZER.value:
        return UserRole.ORGANIZER
    return UserRole.STUDENT


def is_organizer_email(email: str, settings: Settings) -> bool:
    """Return True if the normalized email is in organizer or admin config."""
    return email.strip().lower() in settings.organizer_email_set


def _validate_decoded_claims(claims: dict[str, Any], settings: Settings) -> AuthUser:
    uid = str(claims.get("uid") or claims.get("sub") or "").strip()
    email = str(claims.get("email") or "").strip().lower()
    if not uid or not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firebase token is missing required user claims (uid/email).",
        )

    if not claims.get("email_verified", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your Google account email is not verified.",
        )

    role = resolve_user_role(email, claims, settings)
    is_admin = role == UserRole.ADMIN
    is_organizer = role in (UserRole.ORGANIZER, UserRole.ADMIN)

    allowed_domains = settings.allowed_domain_set
    if allowed_domains:
        domain = email.split("@", 1)[-1]
        if domain not in allowed_domains and not is_organizer:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    "Sign-in is restricted to approved college domains: "
                    f"{', '.join(sorted(allowed_domains))}."
                ),
            )

    name = str(claims.get("name") or email.split("@", 1)[0]).strip()
    picture = claims.get("picture")
    return AuthUser(
        uid=uid,
        email=email,
        name=name,
        picture=str(picture) if picture else None,
        role=role,
        is_organizer=is_organizer,
        is_admin=is_admin,
    )


def sync_firebase_role_claim_sync(user: AuthUser, existing_claim_role: str | None, settings: Settings) -> None:
    """Sync Firebase Auth custom user claims (`role`) when config elevates or demotes a user."""
    if existing_claim_role == user.role.value:
        return
    try:
        app = ensure_firebase_app(settings)
        firebase_auth.set_custom_user_claims(
            user.uid,
            {"role": user.role.value},
            app=app,
        )
    except Exception:
        # Non-fatal when running with mocked auth or emulator without Auth emulator
        pass


def verify_firebase_id_token_sync(raw_id_token: str, settings: Settings) -> AuthUser:
    """Verify a Firebase ID token synchronously using Firebase Admin SDK."""
    app = ensure_firebase_app(settings)
    try:
        claims = firebase_auth.verify_id_token(raw_id_token, app=app, check_revoked=False)
    except (
        firebase_auth.InvalidIdTokenError,
        firebase_auth.ExpiredIdTokenError,
        firebase_auth.RevokedIdTokenError,
        ValueError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Firebase ID token.",
        ) from exc

    return _validate_decoded_claims(claims, settings)


def verify_firebase_session_cookie_sync(session_cookie: str, settings: Settings) -> AuthUser:
    """Verify a Firebase __session cookie synchronously using Firebase Admin SDK."""
    app = ensure_firebase_app(settings)
    try:
        claims = firebase_auth.verify_session_cookie(
            session_cookie,
            app=app,
            check_revoked=True,
        )
    except (
        firebase_auth.InvalidSessionCookieError,
        firebase_auth.ExpiredSessionCookieError,
        firebase_auth.RevokedSessionCookieError,
        ValueError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Firebase session cookie.",
        ) from exc

    return _validate_decoded_claims(claims, settings)


def create_firebase_session_cookie_sync(raw_id_token: str, settings: Settings) -> str:
    """Mint an HTTP-only Firebase session cookie from a freshly issued Firebase ID token."""
    app = ensure_firebase_app(settings)
    expires_in = timedelta(seconds=settings.session_max_age_seconds)
    try:
        return firebase_auth.create_session_cookie(
            raw_id_token,
            expires_in=expires_in,
            app=app,
        )
    except (
        firebase_auth.InvalidIdTokenError,
        firebase_auth.ExpiredIdTokenError,
        firebase_auth.RevokedIdTokenError,
        ValueError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not create session from Firebase ID token.",
        ) from exc


async def verify_firebase_id_token(raw_id_token: str, settings: Settings) -> AuthUser:
    """Verify Firebase ID token off the event loop."""
    return await run_in_threadpool(verify_firebase_id_token_sync, raw_id_token, settings)


async def verify_firebase_session_cookie(session_cookie: str, settings: Settings) -> AuthUser:
    """Verify Firebase session cookie off the event loop."""
    return await run_in_threadpool(verify_firebase_session_cookie_sync, session_cookie, settings)


async def create_firebase_session_cookie(raw_id_token: str, settings: Settings) -> str:
    """Create Firebase session cookie off the event loop."""
    return await run_in_threadpool(create_firebase_session_cookie_sync, raw_id_token, settings)


async def get_optional_user(
    request: Request,
    bearer: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthUser | None:
    """Authenticate via Authorization Bearer ID token or Firebase __session cookie."""
    if bearer and bearer.credentials:
        return await verify_firebase_id_token(bearer.credentials, settings)

    session_cookie = request.cookies.get(settings.session_cookie_name)
    if session_cookie:
        try:
            return await verify_firebase_session_cookie(session_cookie, settings)
        except HTTPException:
            return None

    return None


def get_current_user(
    user: AuthUser | None = Depends(get_optional_user),
) -> AuthUser:
    """Require an authenticated Firebase user."""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in with Google via Firebase.",
        )
    return user


def require_organizer(
    user: AuthUser = Depends(get_current_user),
) -> AuthUser:
    """Require the signed-in Firebase user to have organizer or admin role."""
    if not user.is_organizer:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organizer privileges required to access this resource.",
        )
    return user


def require_admin(
    user: AuthUser = Depends(get_current_user),
) -> AuthUser:
    """Require the signed-in Firebase user to have admin role."""
    if not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required to access this resource.",
        )
    return user
