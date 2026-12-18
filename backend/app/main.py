"""FastAPI application entrypoint for Campus Event Registration & Check-In (Firebase backend)."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes import admin, auth, events, organizer, registrations
from app.core.config import Settings, get_settings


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

    @app.api_route("/api/health", methods=["GET", "HEAD"], tags=["System"])
    def health_check() -> dict[str, str]:
        return {"status": "ok", "backend": "firebase"}

    @app.get("/", tags=["System"])
    def root() -> dict[str, str]:
        """Return API metadata."""
        return {
            "app": resolved_settings.app_name,
            "event": resolved_settings.event_name,
            "backend": "firebase-auth + firestore",
            "docs": "/docs",
            "health": "/api/health",
        }

    return app


app = create_app()
