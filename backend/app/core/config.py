"""Application configuration for FastAPI + Firebase Auth and Cloud Firestore."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Centralized settings loaded from environment variables and backend/.env."""

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Campus Event Registration & Check-In"
    event_name: str = "Campus Tech & Innovation Summit"
    default_event_capacity: int = Field(default=100, ge=1, le=50000)
    environment: Literal["development", "production", "test"] = "development"

    # Signing secret for one-time QR passes (HMAC-SHA256). Override in production!
    pass_signing_secret: str = "dev-qr-signing-secret-change-in-production"

    # Firebase Admin SDK (backend auth verification + Firestore)
    firebase_project_id: str = ""
    firebase_credentials_path: str = ""
    firebase_credentials_json: str = ""

    # Firebase Web App public config (served to SPA via GET /api/auth/config)
    firebase_api_key: str = ""
    firebase_auth_domain: str = ""
    firebase_app_id: str = ""
    firebase_storage_bucket: str = ""
    firebase_messaging_sender_id: str = ""

    # Session cookie settings (__session is also compatible with Firebase Hosting rewrites)
    session_cookie_name: str = "__session"
    session_max_age_seconds: int = 60 * 60 * 24 * 5  # 5 days (Firebase max is 14 days)
    session_https_only: bool = False
    session_same_site: Literal["lax", "strict", "none"] = "lax"

    # Comma-separated list of designated admin and organizer Google emails
    admin_emails: str = ""
    organizer_emails: str = ""

    # Optional comma-separated campus domain restriction (e.g. "msit.edu.in")
    allowed_email_domains: str = ""

    # CORS origins for local dev or split hosting (Render injects RENDER_EXTERNAL_URL automatically)
    cors_origins: str = "http://localhost:8000,http://127.0.0.1:8000,http://localhost:5173,http://127.0.0.1:5173"
    render_external_url: str = ""

    @property
    def admin_email_set(self) -> set[str]:
        """Normalized lowercase set of designated admin emails."""
        return {
            email.strip().lower()
            for email in self.admin_emails.split(",")
            if email.strip()
        }

    @property
    def organizer_email_set(self) -> set[str]:
        """Normalized lowercase set of designated organizer emails (admins included)."""
        emails = {
            email.strip().lower()
            for email in self.organizer_emails.split(",")
            if email.strip()
        }
        return emails | self.admin_email_set

    @property
    def allowed_domain_set(self) -> set[str]:
        """Normalized lowercase set of allowed email domains (empty means unrestricted)."""
        return {
            domain.strip().lower().lstrip("@")
            for domain in self.allowed_email_domains.split(",")
            if domain.strip()
        }

    @property
    def cors_origin_list(self) -> list[str]:
        """List of allowed CORS origins."""
        origins = [
            origin.strip().rstrip("/")
            for origin in self.cors_origins.split(",")
            if origin.strip()
        ]
        render_url = self.render_external_url.strip().rstrip("/")
        if render_url and render_url not in origins:
            origins.append(render_url)
        return origins

    @property
    def firebase_web_configured(self) -> bool:
        """Whether public Firebase Web SDK configuration is populated."""
        return bool(
            self.firebase_api_key.strip()
            and self.firebase_auth_domain.strip()
            and self.firebase_project_id.strip()
        )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
