"""Domain enums and timestamp helpers for Firestore event & registration records."""

from datetime import datetime, timezone
from enum import StrEnum


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class UserRole(StrEnum):
    """Application role hierarchy."""

    STUDENT = "student"
    ORGANIZER = "organizer"
    ADMIN = "admin"


class RegistrationStatus(StrEnum):
    """Lifecycle status of a student's event registration."""

    REGISTERED = "REGISTERED"
    WAITLISTED = "WAITLISTED"
    CHECKED_IN = "CHECKED_IN"
    CANCELLED = "CANCELLED"
