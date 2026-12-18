"""Admin-only event creation and cross-event analytics endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, status

from app.core.config import Settings, get_settings
from app.core.firebase import get_firestore_db
from app.core.security import require_admin
from app.models.schemas import (
    AnalyticsOverviewResponse,
    AuthUser,
    EventCreate,
    EventSummaryResponse,
)
from app.services import events as event_service
from app.services import registrations as registration_service

router = APIRouter(prefix="/api/admin", tags=["Admin"])


@router.post(
    "/events",
    response_model=EventSummaryResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_event(
    payload: EventCreate,
    _admin: AuthUser = Depends(require_admin),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> EventSummaryResponse:
    """Create a new campus event with capacity and assigned organizer emails (admin-only)."""
    return event_service.create_event(db, payload, settings)


@router.get("/analytics", response_model=AnalyticsOverviewResponse)
def get_admin_analytics(
    admin: AuthUser = Depends(require_admin),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> AnalyticsOverviewResponse:
    """Return attendance, waitlist, and feedback analytics across all events."""
    return registration_service.get_analytics_overview(db, admin, settings)
