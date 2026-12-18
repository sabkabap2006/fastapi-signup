"""Organizer-only check-in dashboard, live SSE stream, offline batch sync, CSV export, and analytics."""

import asyncio
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse

from app.core.config import Settings, get_settings
from app.core.firebase import get_firestore_db
from app.core.security import require_organizer
from app.models.enums import RegistrationStatus
from app.models.schemas import (
    AnalyticsOverviewResponse,
    AuthUser,
    CheckInRequest,
    OfflineBatchCheckInRequest,
    OfflineBatchCheckInResponse,
    OrganizerRegistrationResponse,
    OrganizerRegistrationsListResponse,
    OrganizerStatsResponse,
)
from app.services import events as event_service
from app.services import registrations as registration_service

router = APIRouter(prefix="/api/organizer", tags=["Organizer Check-In"])


@router.get("/analytics", response_model=AnalyticsOverviewResponse)
def get_organizer_analytics(
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> AnalyticsOverviewResponse:
    """Return per-event attendance & feedback analytics for events this organizer manages."""
    return registration_service.get_analytics_overview(db, organizer, settings)


# ---------------------------------------------------------------------------
# Per-event organizer routes (enforces event-level organizer assignment)
# ---------------------------------------------------------------------------


@router.get("/events/{event_id}/stats", response_model=OrganizerStatsResponse)
def get_event_stats(
    event_id: str,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OrganizerStatsResponse:
    resolved_id, _ = event_service.require_event_manager(db, event_id, organizer, settings)
    return registration_service.get_organizer_stats(db, settings, event_id=resolved_id)


@router.get("/events/{event_id}/registrations", response_model=OrganizerRegistrationsListResponse)
def list_event_registrations(
    event_id: str,
    q: str | None = Query(default=None, max_length=120),
    status_filter: RegistrationStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OrganizerRegistrationsListResponse:
    resolved_id, _ = event_service.require_event_manager(db, event_id, organizer, settings)
    items, total_matching, stats = registration_service.list_registrations(
        db,
        settings,
        event_id=resolved_id,
        q=q,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )
    return OrganizerRegistrationsListResponse(
        items=items,
        total_matching=total_matching,
        stats=stats,
    )


@router.post("/events/{event_id}/check-in", response_model=OrganizerRegistrationResponse)
def check_in_event_student(
    event_id: str,
    payload: CheckInRequest,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OrganizerRegistrationResponse:
    resolved_id, _ = event_service.require_event_manager(db, event_id, organizer, settings)
    if payload.registration_id is None and payload.identifier is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either registration_id or identifier (signed QR token, pass code, roll number, or email).",
        )
    return registration_service.check_in_registration(
        db,
        settings,
        organizer_email=organizer.email,
        event_id=resolved_id,
        registration_id=payload.registration_id,
        identifier=payload.identifier,
    )


@router.post("/events/{event_id}/check-in/batch", response_model=OfflineBatchCheckInResponse)
def batch_sync_offline_check_ins(
    event_id: str,
    payload: OfflineBatchCheckInRequest,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OfflineBatchCheckInResponse:
    """Replay offline-queued gate scans once connectivity returns."""
    resolved_id, _ = event_service.require_event_manager(db, event_id, organizer, settings)
    return registration_service.batch_offline_check_in(
        db,
        settings,
        organizer_email=organizer.email,
        event_id=resolved_id,
        scans=payload.scans,
    )


@router.post(
    "/events/{event_id}/registrations/{registration_id}/check-in",
    response_model=OrganizerRegistrationResponse,
)
def check_in_event_registration_by_id(
    event_id: str,
    registration_id: str,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OrganizerRegistrationResponse:
    resolved_id, _ = event_service.require_event_manager(db, event_id, organizer, settings)
    return registration_service.check_in_registration(
        db,
        settings,
        organizer_email=organizer.email,
        event_id=resolved_id,
        registration_id=registration_id,
    )


@router.post(
    "/events/{event_id}/registrations/{registration_id}/undo-check-in",
    response_model=OrganizerRegistrationResponse,
)
def undo_event_check_in_registration(
    event_id: str,
    registration_id: str,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OrganizerRegistrationResponse:
    resolved_id, _ = event_service.require_event_manager(db, event_id, organizer, settings)
    return registration_service.undo_check_in_registration(
        db,
        registration_id,
        settings,
        event_id=resolved_id,
    )


@router.get("/events/{event_id}/export.csv")
def export_event_attendance_csv(
    event_id: str,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Download attendee and check-in records as a formula-safe CSV file."""
    resolved_id, _ = event_service.require_event_manager(db, event_id, organizer, settings)
    csv_body = registration_service.export_registrations_csv(db, resolved_id, settings)
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{resolved_id}-attendance.csv"'},
    )


@router.get("/events/{event_id}/stream")
async def stream_event_dashboard(
    event_id: str,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Server-Sent Events feed powered by Firestore real-time `on_snapshot` listeners."""
    resolved_id, _ = event_service.require_event_manager(db, event_id, organizer, settings)

    def _build_snapshot_payload() -> str:
        items, total_matching, stats = registration_service.list_registrations(
            db,
            settings,
            event_id=resolved_id,
            limit=200,
            offset=0,
        )
        payload = OrganizerRegistrationsListResponse(
            items=items,
            total_matching=total_matching,
            stats=stats,
        )
        return payload.model_dump_json()

    async def event_stream():
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=16)
        watch = None

        col_ref = db.collection(registration_service.REGISTRATIONS_COLLECTION)
        if hasattr(col_ref, "on_snapshot"):
            def _on_snapshot(_col_snapshot, _changes, _read_time):
                try:
                    data_json = _build_snapshot_payload()
                    loop.call_soon_threadsafe(
                        lambda: queue.put_nowait(data_json) if not queue.full() else None
                    )
                except Exception:
                    pass

            watch = col_ref.on_snapshot(_on_snapshot)

        try:
            yield f"event: update\ndata: {_build_snapshot_payload()}\n\n"
            while True:
                try:
                    data_json = await asyncio.wait_for(queue.get(), timeout=20.0)
                    yield f"event: update\ndata: {data_json}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            if watch is not None and hasattr(watch, "unsubscribe"):
                watch.unsubscribe()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# Default-event backward-compatible routes
# ---------------------------------------------------------------------------


@router.get("/stats", response_model=OrganizerStatsResponse)
def get_organizer_stats(
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OrganizerStatsResponse:
    """Return aggregate counts for the default campus event."""
    event_service.require_event_manager(db, event_service.DEFAULT_EVENT_ID, organizer, settings)
    return registration_service.get_organizer_stats(
        db, settings, event_id=event_service.DEFAULT_EVENT_ID
    )


@router.get("/registrations", response_model=OrganizerRegistrationsListResponse)
def list_registrations(
    q: str | None = Query(
        default=None,
        max_length=120,
        description="Search by name, roll number, email, pass code, or branch",
    ),
    status_filter: RegistrationStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OrganizerRegistrationsListResponse:
    """List and filter registrations for the default campus event."""
    event_service.require_event_manager(db, event_service.DEFAULT_EVENT_ID, organizer, settings)
    items, total_matching, stats = registration_service.list_registrations(
        db,
        settings,
        event_id=event_service.DEFAULT_EVENT_ID,
        q=q,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )
    return OrganizerRegistrationsListResponse(
        items=items,
        total_matching=total_matching,
        stats=stats,
    )


@router.post("/check-in", response_model=OrganizerRegistrationResponse)
def check_in_student(
    payload: CheckInRequest,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OrganizerRegistrationResponse:
    """Check in a student on the default campus event."""
    event_service.require_event_manager(db, event_service.DEFAULT_EVENT_ID, organizer, settings)
    if payload.registration_id is None and payload.identifier is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either registration_id or identifier (signed QR token, pass code, roll number, or email).",
        )

    return registration_service.check_in_registration(
        db,
        settings,
        organizer_email=organizer.email,
        event_id=event_service.DEFAULT_EVENT_ID,
        registration_id=payload.registration_id,
        identifier=payload.identifier,
    )


@router.post(
    "/registrations/{registration_id}/check-in",
    response_model=OrganizerRegistrationResponse,
)
def check_in_registration_by_id(
    registration_id: str,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OrganizerRegistrationResponse:
    """Check in a student directly by registration ID on the default campus event."""
    event_service.require_event_manager(db, event_service.DEFAULT_EVENT_ID, organizer, settings)
    return registration_service.check_in_registration(
        db,
        settings,
        organizer_email=organizer.email,
        event_id=event_service.DEFAULT_EVENT_ID,
        registration_id=registration_id,
    )


@router.post(
    "/registrations/{registration_id}/undo-check-in",
    response_model=OrganizerRegistrationResponse,
)
def undo_check_in_registration(
    registration_id: str,
    organizer: AuthUser = Depends(require_organizer),
    db: Any = Depends(get_firestore_db),
    settings: Settings = Depends(get_settings),
) -> OrganizerRegistrationResponse:
    """Revert an accidental check-in back to REGISTERED on the default campus event."""
    event_service.require_event_manager(db, event_service.DEFAULT_EVENT_ID, organizer, settings)
    return registration_service.undo_check_in_registration(
        db,
        registration_id,
        settings,
        event_id=event_service.DEFAULT_EVENT_ID,
    )
