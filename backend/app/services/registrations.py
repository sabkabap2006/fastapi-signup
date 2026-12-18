"""Cloud Firestore persistence and atomic transactions for registrations, waitlist, signed QR check-in, export, and analytics."""

import csv
import hashlib
import io
import secrets
from datetime import datetime
from typing import Any

from fastapi import HTTPException, status
from firebase_admin import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from app.core.config import Settings
from app.core.qr import is_signed_qr_token, sign_qr_pass, verify_qr_pass
from app.models.enums import RegistrationStatus, utcnow
from app.models.schemas import (
    AnalyticsOverviewResponse,
    AuthUser,
    DigitalPassResponse,
    EventAnalyticsItem,
    FeedbackCreate,
    FeedbackResponse,
    OfflineBatchCheckInItem,
    OfflineBatchCheckInResponse,
    OfflineBatchCheckInResultItem,
    OrganizerRegistrationResponse,
    OrganizerStatsResponse,
    RegistrationCreate,
)
from app.services import events as event_service

REGISTRATIONS_COLLECTION = "registrations"
ROLL_NUMBERS_COLLECTION = "roll_numbers"
PASS_CODES_COLLECTION = "pass_codes"
FEEDBACK_COLLECTION = "feedback"
NOTIFICATIONS_COLLECTION = "notifications"


def _registration_doc_id(event_id: str, uid: str) -> str:
    if event_id == event_service.DEFAULT_EVENT_ID:
        return uid
    return f"{event_id}__{uid}"


def _roll_lock_id(event_id: str, roll_number: str) -> str:
    """Hash normalized roll_number scoped by event so slashes/special chars are safe Firestore doc IDs."""
    key = roll_number.strip().upper()
    if event_id != event_service.DEFAULT_EVENT_ID:
        key = f"{event_id}:{key}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _doc_to_dict(snapshot: Any) -> dict[str, Any]:
    data = dict(snapshot.to_dict() or {})
    data.setdefault("id", snapshot.id)
    data.setdefault("event_id", event_service.DEFAULT_EVENT_ID)
    return data


def _attach_qr_token(record: dict[str, Any], settings: Settings) -> dict[str, Any]:
    enriched = dict(record)
    status_val = enriched.get("status")
    nonce = enriched.get("pass_nonce")
    if (
        status_val in (RegistrationStatus.REGISTERED.value, RegistrationStatus.CHECKED_IN.value)
        and nonce
        and enriched.get("pass_code")
    ):
        enriched["qr_token"] = sign_qr_pass(
            registration_id=str(enriched["id"]),
            event_id=str(enriched.get("event_id") or event_service.DEFAULT_EVENT_ID),
            pass_code=str(enriched["pass_code"]),
            nonce=str(nonce),
            secret=settings.pass_signing_secret,
        )
    else:
        enriched["qr_token"] = None
    return enriched


def _format_checkin_time(dt_value: Any) -> str:
    if isinstance(dt_value, datetime):
        return dt_value.strftime("%b %d, %Y at %I:%M %p UTC")
    return str(dt_value or "earlier")


def _compute_stats(records: list[dict[str, Any]], capacity: int = 0) -> OrganizerStatsResponse:
    registered = sum(
        1 for rec in records if rec.get("status") == RegistrationStatus.REGISTERED.value
    )
    checked_in = sum(
        1 for rec in records if rec.get("status") == RegistrationStatus.CHECKED_IN.value
    )
    waitlisted = sum(
        1 for rec in records if rec.get("status") == RegistrationStatus.WAITLISTED.value
    )
    cancelled = sum(
        1 for rec in records if rec.get("status") == RegistrationStatus.CANCELLED.value
    )
    # No-shows are confirmed seat holders who have not checked in
    no_shows = registered
    total_active = registered + checked_in + waitlisted
    return OrganizerStatsResponse(
        total=total_active,
        registered=registered,
        checked_in=checked_in,
        waitlisted=waitlisted,
        cancelled=cancelled,
        no_shows=no_shows,
        capacity=capacity,
    )


def _sanitize_csv_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


def get_registration_for_user(
    db: Any,
    user: AuthUser,
    settings: Settings,
    event_id: str = event_service.DEFAULT_EVENT_ID,
) -> DigitalPassResponse | None:
    """Fetch a student's active or waitlisted Digital Event Pass for a given event."""
    doc_id = _registration_doc_id(event_id, user.uid)
    snap = db.collection(REGISTRATIONS_COLLECTION).document(doc_id).get()
    if snap.exists:
        data = _doc_to_dict(snap)
        if data.get("status") != RegistrationStatus.CANCELLED.value:
            return DigitalPassResponse.model_validate(_attach_qr_token(data, settings))
        return None

    matches = (
        db.collection(REGISTRATIONS_COLLECTION)
        .where(filter=FieldFilter("email", "==", user.email.lower()))
        .where(filter=FieldFilter("event_id", "==", event_id))
        .limit(5)
        .get()
    )
    for match in matches:
        data = _doc_to_dict(match)
        if data.get("status") != RegistrationStatus.CANCELLED.value:
            return DigitalPassResponse.model_validate(_attach_qr_token(data, settings))
    return None


def get_user_notifications(db: Any, uid: str, event_id: str | None = None) -> list[str]:
    """Return any waitlist promotion / event notifications for the signed-in student."""
    docs = (
        db.collection(NOTIFICATIONS_COLLECTION)
        .where(filter=FieldFilter("uid", "==", uid))
        .limit(10)
        .get()
    )
    messages: list[str] = []
    for doc in docs:
        data = dict(doc.to_dict() or {})
        if event_id and data.get("event_id") != event_id:
            continue
        msg = data.get("message")
        if msg:
            messages.append(str(msg))
    return messages


def create_registration(
    db: Any,
    user: AuthUser,
    payload: RegistrationCreate,
    settings: Settings,
    event_id: str = event_service.DEFAULT_EVENT_ID,
) -> DigitalPassResponse:
    """Atomically register or waitlist a student inside a Firestore transaction."""
    if payload.email is not None and payload.email != user.email.lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Submitted email must match your signed-in Google account email.",
        )

    resolved_event_id, _event_data = event_service.get_event_data_or_404(db, event_id, settings)

    # Check if an active registration already exists for this email on this event
    existing_email_docs = (
        db.collection(REGISTRATIONS_COLLECTION)
        .where(filter=FieldFilter("email", "==", user.email.lower()))
        .limit(10)
        .get()
    )
    for existing_doc in existing_email_docs:
        existing_data = _doc_to_dict(existing_doc)
        if (
            existing_data.get("event_id") == resolved_event_id
            and existing_data.get("status") != RegistrationStatus.CANCELLED.value
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="You have already registered for this event. View your Digital Event Pass instead.",
            )

    reg_doc_id = _registration_doc_id(resolved_event_id, user.uid)
    reg_ref = db.collection(REGISTRATIONS_COLLECTION).document(reg_doc_id)
    roll_ref = db.collection(ROLL_NUMBERS_COLLECTION).document(
        _roll_lock_id(resolved_event_id, payload.roll_number)
    )
    event_ref = db.collection(event_service.EVENTS_COLLECTION).document(resolved_event_id)

    for _ in range(5):
        pass_code = f"PASS-{secrets.token_hex(4).upper()}"
        pass_nonce = secrets.token_hex(8)
        pass_ref = db.collection(PASS_CODES_COLLECTION).document(pass_code)
        now = utcnow()

        transaction = db.transaction()

        @firestore.transactional
        def _run_create(txn):
            event_snap = event_ref.get(transaction=txn)
            reg_snap = reg_ref.get(transaction=txn)
            roll_snap = roll_ref.get(transaction=txn)
            pass_snap = pass_ref.get(transaction=txn)

            if not event_snap.exists:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Event '{resolved_event_id}' not found.",
                )

            if reg_snap.exists:
                existing_reg = _doc_to_dict(reg_snap)
                if existing_reg.get("status") != RegistrationStatus.CANCELLED.value:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="You have already registered for this event. View your Digital Event Pass instead.",
                    )

            if roll_snap.exists:
                roll_owner = (roll_snap.to_dict() or {}).get("uid")
                if roll_owner != user.uid:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail="A registration with this roll number already exists.",
                    )

            if pass_snap.exists:
                return None

            ev_data = dict(event_snap.to_dict() or {})
            capacity = int(ev_data.get("capacity") or settings.default_event_capacity)
            registered_count = int(ev_data.get("registered_count") or 0)
            waitlist_count = int(ev_data.get("waitlist_count") or 0)
            waitlist_seq = int(ev_data.get("waitlist_seq") or 0)

            if registered_count < capacity:
                assigned_status = RegistrationStatus.REGISTERED.value
                waitlist_position = None
                event_updates = {"registered_count": registered_count + 1}
            else:
                assigned_status = RegistrationStatus.WAITLISTED.value
                waitlist_seq += 1
                waitlist_position = waitlist_seq
                event_updates = {
                    "waitlist_count": waitlist_count + 1,
                    "waitlist_seq": waitlist_seq,
                }

            record = {
                "id": reg_doc_id,
                "event_id": resolved_event_id,
                "uid": user.uid,
                "email": user.email.lower(),
                "name": payload.name,
                "roll_number": payload.roll_number,
                "branch": payload.branch,
                "phone": payload.phone,
                "year": payload.year,
                "pass_code": pass_code,
                "pass_nonce": pass_nonce,
                "status": assigned_status,
                "waitlist_position": waitlist_position,
                "promoted_at": None,
                "feedback_submitted": False,
                "registered_at": now,
                "checked_in_at": None,
                "checked_in_by": None,
                "cancelled_at": None,
            }

            txn.update(event_ref, event_updates)
            txn.set(reg_ref, record)
            txn.set(
                roll_ref,
                {
                    "uid": user.uid,
                    "event_id": resolved_event_id,
                    "roll_number": payload.roll_number,
                },
            )
            txn.set(
                pass_ref,
                {
                    "uid": user.uid,
                    "registration_id": reg_doc_id,
                    "event_id": resolved_event_id,
                    "pass_code": pass_code,
                },
            )
            return record

        created = _run_create(transaction)
        if created is not None:
            return DigitalPassResponse.model_validate(_attach_qr_token(created, settings))

    raise HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Could not generate a unique pass code. Please try again.",
    )


def cancel_registration(
    db: Any,
    user: AuthUser,
    settings: Settings,
    event_id: str = event_service.DEFAULT_EVENT_ID,
) -> dict[str, Any]:
    """Cancel a student's registration, invalidate their pass, and auto-promote next waitlisted student."""
    resolved_event_id, event_data = event_service.get_event_data_or_404(db, event_id, settings)
    reg_doc_id = _registration_doc_id(resolved_event_id, user.uid)
    reg_ref = db.collection(REGISTRATIONS_COLLECTION).document(reg_doc_id)
    event_ref = db.collection(event_service.EVENTS_COLLECTION).document(resolved_event_id)

    waitlist_query = (
        db.collection(REGISTRATIONS_COLLECTION)
        .where(filter=FieldFilter("event_id", "==", resolved_event_id))
        .where(filter=FieldFilter("status", "==", RegistrationStatus.WAITLISTED.value))
        .order_by("waitlist_position", direction=firestore.Query.ASCENDING)
        .limit(1)
    )

    transaction = db.transaction()

    @firestore.transactional
    def _run_cancel(txn):
        event_snap = event_ref.get(transaction=txn)
        reg_snap = reg_ref.get(transaction=txn)

        if not reg_snap.exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active registration found to cancel.",
            )

        reg_data = _doc_to_dict(reg_snap)
        current_status = reg_data.get("status")
        if current_status == RegistrationStatus.CANCELLED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Registration is already cancelled.",
            )
        if current_status == RegistrationStatus.CHECKED_IN.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot cancel after check-in. Ask an organizer to undo check-in first.",
            )

        waitlist_snaps = waitlist_query.get(transaction=txn)
        ev_data = dict((event_snap.to_dict() if event_snap.exists else event_data) or {})
        registered_count = int(ev_data.get("registered_count") or 0)
        waitlist_count = int(ev_data.get("waitlist_count") or 0)
        now = utcnow()

        # Rotate pass_nonce so any screenshot or previously saved QR pass is permanently invalidated
        txn.update(
            reg_ref,
            {
                "status": RegistrationStatus.CANCELLED.value,
                "cancelled_at": now,
                "waitlist_position": None,
                "pass_nonce": f"CANCELLED-{secrets.token_hex(6)}",
            },
        )
        roll_ref = db.collection(ROLL_NUMBERS_COLLECTION).document(
            _roll_lock_id(resolved_event_id, str(reg_data.get("roll_number") or ""))
        )
        txn.delete(roll_ref)

        promoted_uid = None
        if current_status == RegistrationStatus.WAITLISTED.value:
            txn.update(event_ref, {"waitlist_count": max(0, waitlist_count - 1)})
        elif waitlist_snaps:
            next_snap = waitlist_snaps[0]
            next_data = _doc_to_dict(next_snap)
            promoted_uid = str(next_data.get("uid") or next_snap.id)
            next_ref = db.collection(REGISTRATIONS_COLLECTION).document(next_snap.id)
            txn.update(
                next_ref,
                {
                    "status": RegistrationStatus.REGISTERED.value,
                    "waitlist_position": None,
                    "promoted_at": now,
                },
            )
            txn.update(event_ref, {"waitlist_count": max(0, waitlist_count - 1)})
            notif_ref = db.collection(NOTIFICATIONS_COLLECTION).document(
                f"promo_{resolved_event_id}_{promoted_uid}"
            )
            txn.set(
                notif_ref,
                {
                    "uid": promoted_uid,
                    "event_id": resolved_event_id,
                    "type": "WAITLIST_PROMOTED",
                    "message": (
                        f"Good news! A seat opened up for {ev_data.get('title', 'the event')}. "
                        "You have been promoted from the waitlist to a confirmed Digital Pass!"
                    ),
                    "created_at": now,
                },
            )
        else:
            txn.update(event_ref, {"registered_count": max(0, registered_count - 1)})

        return {"ok": True, "cancelled": True, "promoted_uid": promoted_uid}

    return _run_cancel(transaction)


def _records_for_event(db: Any, event_id: str) -> list[dict[str, Any]]:
    docs = (
        db.collection(REGISTRATIONS_COLLECTION)
        .order_by("registered_at", direction=firestore.Query.DESCENDING)
        .stream()
    )
    records = []
    for doc in docs:
        data = _doc_to_dict(doc)
        if data.get("event_id", event_service.DEFAULT_EVENT_ID) == event_id:
            records.append(data)
    return records


def get_organizer_stats(
    db: Any,
    settings: Settings,
    event_id: str = event_service.DEFAULT_EVENT_ID,
) -> OrganizerStatsResponse:
    """Compute aggregate registration, check-in, waitlist, no-show, and cancellation counts."""
    _, ev_data = event_service.get_event_data_or_404(db, event_id, settings)
    records = _records_for_event(db, event_id)
    return _compute_stats(records, capacity=int(ev_data.get("capacity") or 0))


def list_registrations(
    db: Any,
    settings: Settings,
    *,
    event_id: str = event_service.DEFAULT_EVENT_ID,
    q: str | None = None,
    status_filter: RegistrationStatus | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[OrganizerRegistrationResponse], int, OrganizerStatsResponse]:
    """List, search, and filter registrations for an event."""
    _, ev_data = event_service.get_event_data_or_404(db, event_id, settings)
    all_records = _records_for_event(db, event_id)
    stats = _compute_stats(all_records, capacity=int(ev_data.get("capacity") or 0))

    filtered = all_records
    if q and q.strip():
        needle = q.strip().lower()
        filtered = [
            rec
            for rec in filtered
            if any(
                needle in str(rec.get(field) or "").lower()
                for field in ("name", "roll_number", "email", "pass_code", "branch")
            )
        ]

    if status_filter is not None:
        filtered = [
            rec for rec in filtered if rec.get("status") == status_filter.value
        ]

    total_matching = len(filtered)
    sliced = filtered[offset : offset + limit]
    items = [
        OrganizerRegistrationResponse.model_validate(_attach_qr_token(rec, settings))
        for rec in sliced
    ]
    return items, total_matching, stats


def _resolve_registration_id(
    db: Any,
    *,
    event_id: str,
    settings: Settings,
    registration_id: str | None = None,
    identifier: str | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    if registration_id is not None:
        return registration_id, None

    if not identifier:
        return None, None

    ident = identifier.strip()
    if is_signed_qr_token(ident):
        try:
            qr_claims = verify_qr_pass(ident, secret=settings.pass_signing_secret)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        if qr_claims["eid"] != event_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This QR pass belongs to a different event.",
            )
        return str(qr_claims["rid"]), qr_claims

    ident_upper = ident.upper()
    ident_lower = ident.lower()

    pass_snap = db.collection(PASS_CODES_COLLECTION).document(ident_upper).get()
    if pass_snap.exists:
        pdata = pass_snap.to_dict() or {}
        if pdata.get("event_id", event_service.DEFAULT_EVENT_ID) == event_id:
            target = pdata.get("registration_id") or pdata.get("uid")
            return (str(target) if target else None), None

    roll_snap = db.collection(ROLL_NUMBERS_COLLECTION).document(
        _roll_lock_id(event_id, ident_upper)
    ).get()
    if roll_snap.exists:
        rdata = roll_snap.to_dict() or {}
        uid = rdata.get("uid")
        if uid:
            return _registration_doc_id(event_id, str(uid)), None

    email_matches = (
        db.collection(REGISTRATIONS_COLLECTION)
        .where(filter=FieldFilter("email", "==", ident_lower))
        .limit(10)
        .get()
    )
    for match in email_matches:
        mdata = _doc_to_dict(match)
        if (
            mdata.get("event_id", event_service.DEFAULT_EVENT_ID) == event_id
            and mdata.get("status") != RegistrationStatus.CANCELLED.value
        ):
            return match.id, None

    return None, None


def check_in_registration(
    db: Any,
    settings: Settings,
    *,
    organizer_email: str,
    event_id: str = event_service.DEFAULT_EVENT_ID,
    registration_id: str | None = None,
    identifier: str | None = None,
    checked_in_at_override: datetime | None = None,
) -> OrganizerRegistrationResponse:
    """Atomically verify pass (signature + status) and check in a student inside a transaction."""
    resolved_event_id, _ = event_service.get_event_data_or_404(db, event_id, settings)
    target_doc_id, qr_claims = _resolve_registration_id(
        db,
        event_id=resolved_event_id,
        settings=settings,
        registration_id=registration_id,
        identifier=identifier,
    )
    if not target_doc_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student registration not found.",
        )

    reg_ref = db.collection(REGISTRATIONS_COLLECTION).document(target_doc_id)
    event_ref = db.collection(event_service.EVENTS_COLLECTION).document(resolved_event_id)
    transaction = db.transaction()

    @firestore.transactional
    def _run_check_in(txn):
        event_snap = event_ref.get(transaction=txn)
        snap = reg_ref.get(transaction=txn)
        if not snap.exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Student registration not found.",
            )
        data = _doc_to_dict(snap)
        if data.get("event_id", event_service.DEFAULT_EVENT_ID) != resolved_event_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Student registration does not belong to this event.",
            )

        if qr_claims is not None and data.get("pass_nonce") != qr_claims.get("nonce"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This QR pass has been invalidated or reissued.",
            )

        current_status = data.get("status")
        if current_status == RegistrationStatus.CHECKED_IN.value:
            formatted = _format_checkin_time(data.get("checked_in_at"))
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Already checked in at {formatted}.",
            )
        if current_status == RegistrationStatus.CANCELLED.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Pass has been cancelled and cannot be used for entry.",
            )
        if current_status == RegistrationStatus.WAITLISTED.value:
            pos = data.get("waitlist_position")
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Student is still on the waitlist (#{pos or '?'}) without a confirmed seat.",
            )

        now = checked_in_at_override or utcnow()
        updates = {
            "status": RegistrationStatus.CHECKED_IN.value,
            "checked_in_at": now,
            "checked_in_by": organizer_email.lower(),
        }
        txn.update(reg_ref, updates)
        if event_snap.exists:
            ev_data = dict(event_snap.to_dict() or {})
            txn.update(
                event_ref,
                {"checked_in_count": int(ev_data.get("checked_in_count") or 0) + 1},
            )
        data.update(updates)
        return data

    updated = _run_check_in(transaction)
    return OrganizerRegistrationResponse.model_validate(_attach_qr_token(updated, settings))


def batch_offline_check_in(
    db: Any,
    settings: Settings,
    *,
    organizer_email: str,
    event_id: str,
    scans: list[OfflineBatchCheckInItem],
) -> OfflineBatchCheckInResponse:
    """Replay offline-queued check-in scans idempotently."""
    results: list[OfflineBatchCheckInResultItem] = []
    synced = 0
    conflicts = 0
    errors = 0

    for scan in scans:
        try:
            reg = check_in_registration(
                db,
                settings,
                organizer_email=organizer_email,
                event_id=event_id,
                identifier=scan.identifier,
                checked_in_at_override=scan.scanned_at,
            )
            synced += 1
            results.append(
                OfflineBatchCheckInResultItem(
                    client_scan_id=scan.client_scan_id,
                    identifier=scan.identifier,
                    ok=True,
                    status_code=200,
                    message=f"Checked in {reg.name}",
                    registration=reg,
                )
            )
        except HTTPException as exc:
            if exc.status_code == status.HTTP_409_CONFLICT:
                conflicts += 1
            else:
                errors += 1
            results.append(
                OfflineBatchCheckInResultItem(
                    client_scan_id=scan.client_scan_id,
                    identifier=scan.identifier,
                    ok=False,
                    status_code=exc.status_code,
                    message=str(exc.detail),
                    registration=None,
                )
            )

    return OfflineBatchCheckInResponse(
        results=results,
        synced_count=synced,
        conflict_count=conflicts,
        error_count=errors,
    )


def undo_check_in_registration(
    db: Any,
    registration_id: str,
    settings: Settings,
    event_id: str = event_service.DEFAULT_EVENT_ID,
) -> OrganizerRegistrationResponse:
    """Atomically revert an accidental CHECKED_IN back to REGISTERED."""
    reg_ref = db.collection(REGISTRATIONS_COLLECTION).document(registration_id)
    event_ref = db.collection(event_service.EVENTS_COLLECTION).document(event_id)
    transaction = db.transaction()

    @firestore.transactional
    def _run_undo(txn):
        event_snap = event_ref.get(transaction=txn)
        snap = reg_ref.get(transaction=txn)
        if not snap.exists:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Student registration not found.",
            )
        data = _doc_to_dict(snap)
        if data.get("event_id", event_service.DEFAULT_EVENT_ID) != event_id:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Student registration does not belong to this event.",
            )
        if data.get("status") != RegistrationStatus.CHECKED_IN.value:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Student is not currently checked in.",
            )

        updates = {
            "status": RegistrationStatus.REGISTERED.value,
            "checked_in_at": None,
            "checked_in_by": None,
        }
        txn.update(reg_ref, updates)
        if event_snap.exists:
            ev_data = dict(event_snap.to_dict() or {})
            txn.update(
                event_ref,
                {"checked_in_count": max(0, int(ev_data.get("checked_in_count") or 0) - 1)},
            )
        data.update(updates)
        return data

    updated = _run_undo(transaction)
    return OrganizerRegistrationResponse.model_validate(_attach_qr_token(updated, settings))


def submit_feedback(
    db: Any,
    event_id: str,
    user: AuthUser,
    payload: FeedbackCreate,
    settings: Settings,
) -> FeedbackResponse:
    """Submit post-event feedback, strictly unlocked only after check-in."""
    resolved_event_id, _ = event_service.get_event_data_or_404(db, event_id, settings)
    reg_doc_id = _registration_doc_id(resolved_event_id, user.uid)
    reg_ref = db.collection(REGISTRATIONS_COLLECTION).document(reg_doc_id)
    fb_doc_id = f"{resolved_event_id}__{user.uid}"
    fb_ref = db.collection(FEEDBACK_COLLECTION).document(fb_doc_id)

    transaction = db.transaction()

    @firestore.transactional
    def _run_feedback(txn):
        reg_snap = reg_ref.get(transaction=txn)
        fb_snap = fb_ref.get(transaction=txn)

        if not reg_snap.exists:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only checked-in attendees can submit feedback.",
            )
        reg_data = _doc_to_dict(reg_snap)
        if reg_data.get("status") != RegistrationStatus.CHECKED_IN.value:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Feedback unlocks only after you have checked in at the venue.",
            )
        if fb_snap.exists or reg_data.get("feedback_submitted"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="You have already submitted feedback for this event.",
            )

        now = utcnow()
        fb_record = {
            "id": fb_doc_id,
            "event_id": resolved_event_id,
            "uid": user.uid,
            "rating": payload.rating,
            "comment": payload.comment,
            "submitted_at": now,
        }
        txn.set(fb_ref, fb_record)
        txn.update(reg_ref, {"feedback_submitted": True})
        return fb_record

    saved = _run_feedback(transaction)
    return FeedbackResponse.model_validate(saved)


def export_registrations_csv(
    db: Any,
    event_id: str,
    settings: Settings,
) -> str:
    """Export event attendees and live attendance state as a formula-safe CSV string."""
    event_service.get_event_data_or_404(db, event_id, settings)
    records = _records_for_event(db, event_id)

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "Registration ID",
            "Name",
            "Roll Number",
            "Branch",
            "Year",
            "Email",
            "Phone",
            "Pass Code",
            "Status",
            "Waitlist Position",
            "Registered At",
            "Checked In At",
            "Checked In By",
            "Cancelled At",
        ]
    )
    for rec in records:
        writer.writerow(
            [
                _sanitize_csv_cell(rec.get("id")),
                _sanitize_csv_cell(rec.get("name")),
                _sanitize_csv_cell(rec.get("roll_number")),
                _sanitize_csv_cell(rec.get("branch")),
                _sanitize_csv_cell(rec.get("year") or ""),
                _sanitize_csv_cell(rec.get("email")),
                _sanitize_csv_cell(rec.get("phone") or ""),
                _sanitize_csv_cell(rec.get("pass_code")),
                _sanitize_csv_cell(rec.get("status")),
                _sanitize_csv_cell(rec.get("waitlist_position") or ""),
                _sanitize_csv_cell(rec.get("registered_at") or ""),
                _sanitize_csv_cell(rec.get("checked_in_at") or ""),
                _sanitize_csv_cell(rec.get("checked_in_by") or ""),
                _sanitize_csv_cell(rec.get("cancelled_at") or ""),
            ]
        )
    return buffer.getvalue()


def get_analytics_overview(
    db: Any,
    user: AuthUser,
    settings: Settings,
) -> AnalyticsOverviewResponse:
    """Compute per-event attendance, no-show, waitlist, and feedback analytics."""
    all_events = event_service.list_events(db, user, settings)
    manageable = [ev for ev in all_events if ev.can_manage]

    all_regs = [_doc_to_dict(d) for d in db.collection(REGISTRATIONS_COLLECTION).stream()]
    all_feedback = [dict(d.to_dict() or {}) for d in db.collection(FEEDBACK_COLLECTION).stream()]

    items: list[EventAnalyticsItem] = []
    for ev in manageable:
        ev_regs = [r for r in all_regs if r.get("event_id", event_service.DEFAULT_EVENT_ID) == ev.id]
        stats = _compute_stats(ev_regs, capacity=ev.capacity)
        confirmed_total = stats.registered + stats.checked_in
        attendance_rate = (
            round((stats.checked_in / confirmed_total) * 100.0, 1)
            if confirmed_total > 0
            else 0.0
        )

        ev_fb = [f for f in all_feedback if f.get("event_id") == ev.id]
        fb_count = len(ev_fb)
        avg_rating = (
            round(sum(int(f.get("rating") or 0) for f in ev_fb) / fb_count, 2)
            if fb_count > 0
            else None
        )

        items.append(
            EventAnalyticsItem(
                event_id=ev.id,
                title=ev.title,
                capacity=ev.capacity,
                registered=stats.registered,
                checked_in=stats.checked_in,
                waitlisted=stats.waitlisted,
                cancelled=stats.cancelled,
                no_shows=stats.no_shows,
                attendance_rate=attendance_rate,
                feedback_count=fb_count,
                average_rating=avg_rating,
            )
        )

    return AnalyticsOverviewResponse(events=items)
