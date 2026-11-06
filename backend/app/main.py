"""Smart Vitals FastAPI application.

Run locally:  uvicorn app.main:app --app-dir backend --port 8000
API docs:     http://localhost:8000/docs
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError

from app.api.v1 import admin, alerts, auth, clinicians, dashboard, ingest, patients
from app.core.config import get_settings
from app.db.seed import seed
from app.db.session import Base, get_engine, session_factory
from app.ml_runtime.model_service import model_service
from app.services.monitor import monitor_loop

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("smartvitals")

DISCLAIMER = "Educational prototype using SYNTHETIC data only. Not a medical device; not clinically validated."


def init_database(retries: int = 20, delay: float = 2.0) -> None:
    """Create tables (idempotent) and seed demo data, retrying while the database starts up."""
    import time

    import app.models  # noqa: F401 - registers tables

    for attempt in range(1, retries + 1):
        try:
            Base.metadata.create_all(get_engine())
            break
        except OperationalError as exc:
            if attempt == retries:
                raise
            log.warning("Database not ready (%s/%s): %s", attempt, retries, exc.__class__.__name__)
            time.sleep(delay)
    if get_settings().seed_on_startup:
        with session_factory()() as db:
            seed(db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    init_database()
    model_service.load(s.model_path, s.isolation_forest_path, s.model_metadata_path)
    stop = asyncio.Event()
    task = asyncio.create_task(monitor_loop(stop)) if s.monitor_enabled else None
    yield
    stop.set()
    if task:
        await task


app = FastAPI(
    title="Smart Vitals — Intelligent Patient Monitoring API",
    version="1.0.0",
    description=DISCLAIMER,
    lifespan=lifespan,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(OperationalError)
async def db_unavailable(request: Request, exc: OperationalError):
    log.error("Database unavailable: %s", exc.__class__.__name__)
    return JSONResponse(status_code=503, content={"detail": "Database temporarily unavailable; please retry"})


@app.exception_handler(IntegrityError)
async def db_integrity(request: Request, exc: IntegrityError):
    log.warning("Integrity error: %s", exc.orig)
    return JSONResponse(status_code=409, content={"detail": "Request conflicts with existing data"})


@app.exception_handler(SQLAlchemyError)
async def db_error(request: Request, exc: SQLAlchemyError):
    log.exception("Database error")
    return JSONResponse(status_code=503, content={"detail": "Database error; the request was not applied"})


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    errors = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.get("/api/v1/health", tags=["health"])
def health():
    db_ok = True
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:  # noqa: BLE001
        db_ok = False
    return {
        "status": "ok" if db_ok else "degraded",
        "database": db_ok,
        "model_loaded": model_service.available,
        "model_version": model_service.version,
        "fallback_mode": not model_service.available,
        "disclaimer": DISCLAIMER,
    }


for r in (auth.router, patients.router, ingest.router, alerts.router, dashboard.router, clinicians.router, admin.router):
    app.include_router(r, prefix="/api/v1")
