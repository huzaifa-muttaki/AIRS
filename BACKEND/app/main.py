from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, dashboard, projects, reports, validation
from app.core.config import get_settings

settings = get_settings()

app = FastAPI(
    title="AIRS API",
    description="Production Readiness Validation Platform — backend foundation (Phase 2). "
    "See BACKEND_ARCHITECTURE.md and BACKEND/ARCHITECTURE.md for the full design.",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(projects.router)
app.include_router(validation.router)
app.include_router(reports.router)
app.include_router(dashboard.router)


@app.get("/health", tags=["health"])
def health() -> dict:
    """Liveness check only — does not touch the database or Redis, so it
    stays fast and stays up even if a dependency is temporarily down.
    See app/db/session.py's docstring for why engine creation is lazy."""
    return {"status": "healthy", "service": "airs-api", "version": app.version}
