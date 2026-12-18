"""Pydantic schemas for roles, events, signed QR passes, waitlist, check-in, feedback, and analytics."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import RegistrationStatus, UserRole


class AuthUser(BaseModel):
    """Authenticated Firebase user identity and effective role."""

    uid: str
    email: str
    name: str
    picture: str | None = None
    role: UserRole = UserRole.STUDENT
    is_organizer: bool = False
    is_admin: bool = False


class FirebaseSessionLoginRequest(BaseModel):
    """Request body to exchange a Firebase ID token for an HTTP-only __session cookie."""

    id_token: str = Field(..., min_length=10, description="Firebase Auth ID token JWT")


class FirebaseWebConfig(BaseModel):
    """Public Firebase Web SDK configuration for the SPA frontend."""

    apiKey: str = ""
    authDomain: str = ""
    projectId: str = ""
    storageBucket: str = ""
    messagingSenderId: str = ""
    appId: str = ""


class PublicAuthConfigResponse(BaseModel):
    """Non-sensitive auth & event metadata for bootstrapping the SPA."""

    event_name: str
    firebase_web_configured: bool
    firebase: FirebaseWebConfig
    allowed_email_domains: list[str]


class EventCreate(BaseModel):
    """Payload for admins to create a campus event."""

    title: str = Field(..., min_length=2, max_length=140)
    description: str = Field(default="", max_length=1000)
    venue: str = Field(default="Main Campus Auditorium", min_length=1, max_length=160)
    starts_at: datetime
    ends_at: datetime
    capacity: int = Field(default=100, ge=1, le=50000)
    organizer_emails: list[str] = Field(default_factory=list)

    @field_validator("title", "venue")
    @classmethod
    def strip_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned

    @field_validator("organizer_emails")
    @classmethod
    def normalize_organizers(cls, values: list[str]) -> list[str]:
        return sorted({v.strip().lower() for v in values if v and v.strip()})


class EventUpdate(BaseModel):
    """Payload for admins/assigned organizers to update an event."""

    title: str | None = Field(default=None, min_length=2, max_length=140)
    description: str | None = Field(default=None, max_length=1000)
    venue: str | None = Field(default=None, min_length=1, max_length=160)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    capacity: int | None = Field(default=None, ge=1, le=50000)
    organizer_emails: list[str] | None = None

    @field_validator("organizer_emails")
    @classmethod
    def normalize_organizers(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        return sorted({v.strip().lower() for v in values if v and v.strip()})


class EventSummaryResponse(BaseModel):
    """Public/authenticated event details and live seat availability."""

    id: str
    title: str
    description: str = ""
    venue: str = "Main Campus Auditorium"
    starts_at: datetime
    ends_at: datetime
    capacity: int
    registered_count: int = 0
    waitlist_count: int = 0
    checked_in_count: int = 0
    seats_remaining: int = 0
    organizer_emails: list[str] = Field(default_factory=list)
    can_manage: bool = False


class RegistrationCreate(BaseModel):
    """Student event registration submission payload."""

    name: str = Field(..., min_length=1, max_length=120)
    roll_number: str = Field(..., min_length=1, max_length=40)
    branch: str = Field(..., min_length=1, max_length=80)
    email: str | None = Field(
        default=None,
        max_length=255,
        description="Optional; if provided, must match the signed-in Google account email.",
    )
    phone: str | None = Field(default=None, max_length=20)
    year: str | None = Field(default=None, max_length=30)

    @field_validator("name", "branch")
    @classmethod
    def strip_required_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field cannot be blank")
        return cleaned

    @field_validator("roll_number")
    @classmethod
    def normalize_roll_number(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not cleaned:
            raise ValueError("Roll number cannot be blank")
        return cleaned

    @field_validator("email")
    @classmethod
    def normalize_optional_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().lower()
        return cleaned or None

    @field_validator("phone", "year")
    @classmethod
    def strip_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class DigitalPassResponse(BaseModel):
    """Student Digital Event Pass / Waitlist status showing live entry status & signed QR token."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    event_id: str
    pass_code: str
    qr_token: str | None = None
    name: str
    roll_number: str
    branch: str
    email: str
    phone: str | None = None
    year: str | None = None
    status: RegistrationStatus
    waitlist_position: int | None = None
    promoted_at: datetime | None = None
    feedback_submitted: bool = False
    registered_at: datetime
    checked_in_at: datetime | None = None
    cancelled_at: datetime | None = None


class AuthSessionResponse(BaseModel):
    """Current session bootstrap payload for the single-page application."""

    authenticated: bool
    user: AuthUser | None = None
    registration: DigitalPassResponse | None = None
    notifications: list[str] = Field(default_factory=list)


class OrganizerRegistrationResponse(DigitalPassResponse):
    """Extended registration record visible to authorized organizers/admins."""

    checked_in_by: str | None = None


class OrganizerStatsResponse(BaseModel):
    """Aggregate registration, check-in, waitlist, no-show, and cancellation counts."""

    total: int
    registered: int
    checked_in: int
    waitlisted: int = 0
    cancelled: int = 0
    no_shows: int = 0
    capacity: int = 0


class OrganizerRegistrationsListResponse(BaseModel):
    """Paginated/filtered list of registrations for the organizer check-in dashboard."""

    items: list[OrganizerRegistrationResponse]
    total_matching: int
    stats: OrganizerStatsResponse


class CheckInRequest(BaseModel):
    """Check-in lookup payload supporting signed QR token, pass_code, roll_number, email, or id."""

    identifier: str | None = Field(
        default=None,
        max_length=2048,
        description="Signed QR token (QPASS1...), pass code, roll number, or email",
    )
    registration_id: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("identifier", "registration_id")
    @classmethod
    def clean_identifier(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class OfflineBatchCheckInItem(BaseModel):
    """Single queued offline check-in scan."""

    client_scan_id: str = Field(..., min_length=1, max_length=128)
    identifier: str = Field(..., min_length=1, max_length=2048)
    scanned_at: datetime | None = None


class OfflineBatchCheckInRequest(BaseModel):
    """Batch replay payload when an organizer reconnects after offline scanning."""

    scans: list[OfflineBatchCheckInItem] = Field(..., min_length=1, max_length=200)


class OfflineBatchCheckInResultItem(BaseModel):
    """Outcome for an individual queued offline scan."""

    client_scan_id: str
    identifier: str
    ok: bool
    status_code: int
    message: str
    registration: OrganizerRegistrationResponse | None = None


class OfflineBatchCheckInResponse(BaseModel):
    """Summary of offline check-in replay."""

    results: list[OfflineBatchCheckInResultItem]
    synced_count: int
    conflict_count: int
    error_count: int


class FeedbackCreate(BaseModel):
    """Post-event feedback unlocked only after a student is checked in."""

    rating: int = Field(..., ge=1, le=5)
    comment: str = Field(default="", max_length=1000)

    @field_validator("comment")
    @classmethod
    def clean_comment(cls, value: str) -> str:
        return value.strip()


class FeedbackResponse(BaseModel):
    """Stored student feedback response."""

    id: str
    event_id: str
    uid: str
    rating: int
    comment: str
    submitted_at: datetime


class EventAnalyticsItem(BaseModel):
    """Per-event attendance and feedback analytics."""

    event_id: str
    title: str
    capacity: int
    registered: int
    checked_in: int
    waitlisted: int
    cancelled: int
    no_shows: int
    attendance_rate: float
    feedback_count: int
    average_rating: float | None = None


class AnalyticsOverviewResponse(BaseModel):
    """Aggregate analytics across accessible events."""

    events: list[EventAnalyticsItem]
