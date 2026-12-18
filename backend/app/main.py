"""FastAPI application entrypoint for Campus Event Registration & Check-In (Firebase backend)."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import admin, auth, events, organizer, registrations
from app.core.config import Settings, get_settings


def _find_public_dir() -> Path | None:
    """Locate public/ directory either at repo root or container root."""
    app_dir = Path(__file__).resolve().parent
    for parent in (app_dir.parent, app_dir.parent.parent):
        candidate = parent / "public"
        if candidate.is_dir():
            return candidate
    return None


def _find_public_file(filename: str) -> Path | None:
    public_dir = _find_public_dir()
    if public_dir is None:
        return None
    candidate = public_dir / filename
    return candidate if candidate.is_file() else None


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or get_settings()

    app = FastAPI(
        title=resolved_settings.app_name,
        description=(
            "FastAPI + Firebase Auth + Cloud Firestore API for Campus Event Registration, "
            "Signed QR Passes, Waitlist Auto-Promotion, and Live Organizer Check-In."
        ),
        version="0.3.0",
    )

    if resolved_settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.cors_origin_list,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    app.include_router(auth.router)
    app.include_router(events.router)
    app.include_router(admin.router)
    app.include_router(registrations.router)
    app.include_router(organizer.router)

    public_dir = _find_public_dir()
    if public_dir is not None and (public_dir / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=str(public_dir / "assets")), name="assets")

    @app.get("/manifest.webmanifest", include_in_schema=False, response_model=None)
    def pwa_manifest():
        manifest = _find_public_file("manifest.webmanifest")
        if manifest is not None:
            return FileResponse(manifest, media_type="application/manifest+json")
        return {"name": resolved_settings.app_name}

    @app.get("/sw.js", include_in_schema=False, response_model=None)
    def pwa_service_worker():
        sw = _find_public_file("sw.js")
        if sw is not None:
            return FileResponse(sw, media_type="application/javascript")
        return ""

    @app.api_route("/api/health", methods=["GET", "HEAD"], tags=["System"])
    def health_check() -> dict[str, str]:
        return {"status": "ok", "backend": "firebase"}

    @app.get("/", tags=["System"], response_model=None)
    def root():
        """Serve the SPA index.html if present in public/, otherwise return API metadata."""
        index_file = _find_public_file("index.html")
        if index_file is not None:
            return FileResponse(index_file)
        return {
            "app": resolved_settings.app_name,
            "event": resolved_settings.event_name,
            "backend": "firebase-auth + firestore",
            "docs": "/docs",
            "health": "/api/health",
        }

    return app


app = create_app()
