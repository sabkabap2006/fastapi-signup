"""Multi-event listing, student registration/waitlist, cancellation, and post-check-in feedback routes."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.core.config import Settings, get_settings
from app.core.firebase import get_firestore_db
from app.core.security import get_current_user, get_optional_user, require_organizer
from app.models.schemas import (
    AuthUser,
    DigitalPassResponse,
    EventSummaryResponse,
    EventUpdate,
    FeedbackCreate,
    FeedbackResponse,
    RegistrationCreate,
)
from app.services import events as event_service
from app.services import registrations as registration_service

router = APIRouter(prefix="/api/events", tags=["Events & Student Actions"])


@router.get("", response_model=list[EventSummaryResponse])
def list_campus_events(
    user: AuthUser | None = Depends(get_optional_user),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> list[EventSummaryResponse]:
    """List all campus events with live seat counts and organizer permissions."""
    return event_service.list_events(db, user, settings)


@router.patch("/{event_id}", response_model=EventSummaryResponse)
def update_campus_event(
    event_id: str,
    payload: EventUpdate,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> EventSummaryResponse:
    """Update event capacity, schedule, or assigned organizers (role-checked)."""
    return event_service.update_event(db, event_id, payload, organizer, settings)


@router.post(
    "/{event_id}/register",
    response_model=DigitalPassResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_for_event(
    event_id: str,
    payload: RegistrationCreate,
    user: AuthUser = Depends(get_current_user),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> DigitalPassResponse:
    """Register once for an event, or join the waitlist automatically if capacity is full."""
    return registration_service.create_registration(
        db,
        user,
        payload,
        settings,
        event_id=event_id,
    )


@router.get("/{event_id}/my-pass", response_model=DigitalPassResponse)
def get_my_event_pass(
    event_id: str,
    user: AuthUser = Depends(get_current_user),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> DigitalPassResponse:
    """Fetch the signed-in student's Digital Event Pass or waitlist position for an event."""
    registration = registration_service.get_registration_for_user(
        db,
        user,
        settings,
        event_id=event_id,
    )
    if registration is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active registration found for this event.",
        )
    return registration


@router.post("/{event_id}/cancel")
def cancel_event_registration(
    event_id: str,
    user: AuthUser = Depends(get_current_user),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Cancel registration, invalidate pass, and auto-promote next waitlisted student."""
    return registration_service.cancel_registration(
        db,
        user,
        settings,
        event_id=event_id,
    )


@router.post(
    "/{event_id}/feedback",
    response_model=FeedbackResponse,
    status_code=status.HTTP_201_CREATED,
)
def submit_event_feedback(
    event_id: str,
    payload: FeedbackCreate,
    user: AuthUser = Depends(get_current_user),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> FeedbackResponse:
    """Submit post-event feedback (unlocked strictly after venue check-in)."""
    return registration_service.submit_feedback(db, event_id, user, payload, settings)
