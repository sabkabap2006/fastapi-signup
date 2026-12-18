"""Default-event student registration (single-submission) and Digital Event Pass endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import Settings, get_settings
from app.core.firebase import get_firestore_db
from app.core.security import get_current_user
from app.models.schemas import AuthUser, DigitalPassResponse, RegistrationCreate
from app.services import events as event_service
from app.services import registrations as registration_service

router = APIRouter(prefix="/api/registrations", tags=["Student Registration & Pass"])


@router.post(
    "",
    response_model=DigitalPassResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_registration(
    payload: RegistrationCreate,
    user: AuthUser = Depends(get_current_user),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> DigitalPassResponse:
    """Register the signed-in student once for the default event (or waitlist if full)."""
    return registration_service.create_registration(
        db,
        user,
        payload,
        settings,
        event_id=event_service.DEFAULT_EVENT_ID,
    )


@router.get("/me", response_model=DigitalPassResponse)
def get_my_digital_pass(
    user: AuthUser = Depends(get_current_user),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> DigitalPassResponse:
    """Return the signed-in student's Digital Event Pass and live entry status."""
    registration = registration_service.get_registration_for_user(
        db,
        user,
        settings,
        event_id=event_service.DEFAULT_EVENT_ID,
    )
    if registration is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No registration found for this account yet.",
        )
    return registration
