"""Event management, default event seeding, and per-event organizer authorization."""

import re
import secrets
from datetime import timedelta
from typing import Any

from fastapi import HTTPException, status

from app.core.config import Settings
from app.models.enums import utcnow
from app.models.schemas import AuthUser, EventCreate, EventSummaryResponse, EventUpdate

EVENTS_COLLECTION = "events"
DEFAULT_EVENT_ID = "default-event"


def _slugify_title(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    slug = slug[:36] or "event"
    return f"{slug}-{secrets.token_hex(3)}"


def _event_doc_to_summary(
    event_id: str,
    data: dict[str, Any],
    user: AuthUser | None,
    settings: Settings,
) -> EventSummaryResponse:
    capacity = int(data.get("capacity") or settings.default_event_capacity)
    registered_count = int(data.get("registered_count") or 0)
    waitlist_count = int(data.get("waitlist_count") or 0)
    checked_in_count = int(data.get("checked_in_count") or 0)
    organizer_emails = sorted(
        {str(e).strip().lower() for e in (data.get("organizer_emails") or []) if str(e).strip()}
    )

    can_manage = False
    if user is not None:
        can_manage = can_user_manage_event(event_id, data, user, settings)

    return EventSummaryResponse(
        id=event_id,
        title=str(data.get("title") or settings.event_name),
        description=str(data.get("description") or ""),
        venue=str(data.get("venue") or "Main Campus Auditorium"),
        starts_at=data.get("starts_at") or utcnow(),
        ends_at=data.get("ends_at") or (utcnow() + timedelta(hours=3)),
        capacity=capacity,
        registered_count=registered_count,
        waitlist_count=waitlist_count,
        checked_in_count=checked_in_count,
        seats_remaining=max(0, capacity - registered_count),
        organizer_emails=organizer_emails,
        can_manage=can_manage,
    )


def can_user_manage_event(
    event_id: str,
    event_data: dict[str, Any],
    user: AuthUser,
    settings: Settings,
) -> bool:
    """Admins can manage all events; organizers can only manage their assigned events."""
    if user.is_admin:
        return True
    if not user.is_organizer:
        return False

    assigned = {
        str(e).strip().lower()
        for e in (event_data.get("organizer_emails") or [])
        if str(e).strip()
    }
    if user.email.lower() in assigned:
        return True
    # Backward-compatible default event honors ORGANIZER_EMAILS when no explicit list overrides it
    if event_id == DEFAULT_EVENT_ID and not assigned and user.email.lower() in settings.organizer_email_set:
        return True
    return False


def ensure_default_event(db: Any, settings: Settings) -> dict[str, Any]:
    """Create the default campus event document in Firestore if it does not exist yet."""
    ref = db.collection(EVENTS_COLLECTION).document(DEFAULT_EVENT_ID)
    snap = ref.get()
    if snap.exists:
        return dict(snap.to_dict() or {})

    now = utcnow()
    starts_at = (now + timedelta(days=7)).replace(hour=10, minute=0, second=0, microsecond=0)
    ends_at = starts_at + timedelta(hours=4)
    default_doc = {
        "id": DEFAULT_EVENT_ID,
        "title": settings.event_name,
        "description": "Flagship campus technical symposium, workshops, and live project showcase.",
        "venue": "Main Campus Auditorium",
        "starts_at": starts_at,
        "ends_at": ends_at,
        "capacity": settings.default_event_capacity,
        "registered_count": 0,
        "waitlist_count": 0,
        "waitlist_seq": 0,
        "checked_in_count": 0,
        "organizer_emails": sorted(settings.organizer_email_set),
        "created_at": now,
    }
    ref.set(default_doc)
    return default_doc


def get_event_data_or_404(db: Any, event_id: str, settings: Settings) -> tuple[str, dict[str, Any]]:
    """Fetch an event document by ID (auto-seeding default-event if requested)."""
    if event_id == DEFAULT_EVENT_ID:
        return DEFAULT_EVENT_ID, ensure_default_event(db, settings)

    snap = db.collection(EVENTS_COLLECTION).document(event_id).get()
    if not snap.exists:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Event '{event_id}' not found.",
        )
    return snap.id, dict(snap.to_dict() or {})


def require_event_manager(
    db: Any,
    event_id: str,
    user: AuthUser,
    settings: Settings,
) -> tuple[str, dict[str, Any]]:
    """Ensure the user is an admin or an organizer assigned to this specific event."""
    resolved_id, data = get_event_data_or_404(db, event_id, settings)
    if not can_user_manage_event(resolved_id, data, user, settings):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not assigned as an organizer for this event.",
        )
    return resolved_id, data


def list_events(
    db: Any,
    user: AuthUser | None,
    settings: Settings,
) -> list[EventSummaryResponse]:
    """List all events (seeding the default event if none exist)."""
    ensure_default_event(db, settings)
    docs = list(db.collection(EVENTS_COLLECTION).stream())
    summaries = [
        _event_doc_to_summary(doc.id, dict(doc.to_dict() or {}), user, settings)
        for doc in docs
    ]
    summaries.sort(key=lambda ev: ev.starts_at)
    return summaries


def create_event(
    db: Any,
    payload: EventCreate,
    settings: Settings,
) -> EventSummaryResponse:
    """Create a new event (admin-only)."""
    if payload.ends_at <= payload.starts_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Event end time must be after start time.",
        )

    event_id = _slugify_title(payload.title)
    now = utcnow()
    doc = {
        "id": event_id,
        "title": payload.title,
        "description": payload.description,
        "venue": payload.venue,
        "starts_at": payload.starts_at,
        "ends_at": payload.ends_at,
        "capacity": payload.capacity,
        "registered_count": 0,
        "waitlist_count": 0,
        "waitlist_seq": 0,
        "checked_in_count": 0,
        "organizer_emails": payload.organizer_emails,
        "created_at": now,
    }
    db.collection(EVENTS_COLLECTION).document(event_id).set(doc)
    return _event_doc_to_summary(event_id, doc, None, settings)


def update_event(
    db: Any,
    event_id: str,
    payload: EventUpdate,
    user: AuthUser,
    settings: Settings,
) -> EventSummaryResponse:
    """Update event capacity, schedule, or assigned organizers."""
    resolved_id, existing = require_event_manager(db, event_id, user, settings)

    if payload.organizer_emails is not None and not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can reassign event organizers.",
        )

    updates: dict[str, Any] = {}
    for field in ("title", "description", "venue", "starts_at", "ends_at", "capacity", "organizer_emails"):
        val = getattr(payload, field)
        if val is not None:
            updates[field] = val

    new_start = updates.get("starts_at", existing.get("starts_at"))
    new_end = updates.get("ends_at", existing.get("ends_at"))
    if new_start and new_end and new_end <= new_start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Event end time must be after start time.",
        )

    if updates:
        db.collection(EVENTS_COLLECTION).document(resolved_id).update(updates)
        existing.update(updates)

    return _event_doc_to_summary(resolved_id, existing, user, settings)
