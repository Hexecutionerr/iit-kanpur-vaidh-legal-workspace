"""
Vaidh Legal Workspace — FastAPI application entry point.
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.routers import ai, auth, cases, collab, comments_evidence, documents, folders, revisions

app = FastAPI(
    title="Vaidh Legal Workspace",
    description="IIT Kanpur Exploration Lab — Workspace Developer Assignment",
    version="0.3.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------

app.include_router(auth.router)
app.include_router(cases.router)
app.include_router(folders.router)
app.include_router(documents.router)
app.include_router(comments_evidence.router)
app.include_router(collab.router)
app.include_router(revisions.router)
app.include_router(ai.router)


# ---------------------------------------------------------------------------
# Health check (unchanged from Phase 0)
# ---------------------------------------------------------------------------

@app.get("/health")
def health_check() -> dict:
    return {"status": "ok", "service": "vaidh-backend", "version": "0.3.0"}
