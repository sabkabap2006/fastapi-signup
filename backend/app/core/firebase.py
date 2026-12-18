"""Firebase Admin SDK initialization and Cloud Firestore client dependency."""

import base64
import binascii
import json
import os
from functools import lru_cache
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, firestore
from google.auth.credentials import AnonymousCredentials

from app.core.config import BACKEND_DIR, Settings, get_settings


class _EmulatorCredential(credentials.Base):
    """Anonymous credential used only when connecting to the local Firebase Emulator."""

    def get_credential(self):
        return AnonymousCredentials()


def _resolve_credentials_path(raw_path: str) -> Path:
    expanded = Path(os.path.expanduser(raw_path.strip()))
    if expanded.is_absolute() or expanded.exists():
        return expanded
    backend_relative = BACKEND_DIR / expanded
    if backend_relative.exists():
        return backend_relative
    return expanded


def _parse_credentials_json(raw_value: str) -> dict:
    trimmed = raw_value.strip()
    if not trimmed.startswith("{"):
        try:
            trimmed = base64.b64decode(trimmed, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError) as exc:
            raise RuntimeError(
                "FIREBASE_CREDENTIALS_JSON must be valid JSON or base64-encoded JSON."
            ) from exc
    return json.loads(trimmed)


def _build_credential(settings: Settings) -> credentials.Base:
    if settings.firebase_credentials_json.strip():
        raw_info = _parse_credentials_json(settings.firebase_credentials_json)
        return credentials.Certificate(raw_info)

    if settings.firebase_credentials_path.strip():
        cred_path = _resolve_credentials_path(settings.firebase_credentials_path)
        if not cred_path.exists():
            raise RuntimeError(f"Firebase credentials file not found at: {cred_path}")
        return credentials.Certificate(str(cred_path))

    if os.environ.get("FIRESTORE_EMULATOR_HOST", "").strip():
        return _EmulatorCredential()

    # Falls back to GOOGLE_APPLICATION_CREDENTIALS or ADC when available
    return credentials.ApplicationDefault()


@lru_cache
def _init_firebase_app(
    project_id: str,
    credentials_path: str,
    credentials_json: str,
) -> firebase_admin.App:
    """Initialize and cache the default Firebase Admin App."""
    try:
        return firebase_admin.get_app()
    except ValueError:
        pass

    settings = Settings(
        _env_file=None,
        firebase_project_id=project_id,
        firebase_credentials_path=credentials_path,
        firebase_credentials_json=credentials_json,
    )
    cred = _build_credential(settings)
    options = {"projectId": project_id} if project_id.strip() else None
    return firebase_admin.initialize_app(credential=cred, options=options)


def ensure_firebase_app(settings: Settings | None = None) -> firebase_admin.App:
    """Ensure the Firebase Admin SDK is initialized for the active settings."""
    resolved = settings or get_settings()
    return _init_firebase_app(
        resolved.firebase_project_id.strip(),
        resolved.firebase_credentials_path.strip(),
        resolved.firebase_credentials_json.strip(),
    )


def get_firestore_db():
    """FastAPI dependency returning a Cloud Firestore client."""
    settings = get_settings()
    app = ensure_firebase_app(settings)
    return firestore.client(app=app)
