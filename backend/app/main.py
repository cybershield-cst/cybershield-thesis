import asyncio
import contextlib
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import settings
from app.db import engine, get_db
from app.maintenance import cleanup_loop
from app.migrations import run_migrations
from app.modules.account.router import router as account_router
from app.modules.admin.router import router as admin_router
from app.modules.auth.router import router as auth_router
from app.modules.auth.tokens import active_request
from app.modules.folders.router import router as folders_router
from app.modules.forensics.router import router as forensics_router
from app.modules.sharing.router import router as sharing_router
from app.modules.transfers.router import router as transfers_router
from app.security import keystore
from app.storage import ensure_buckets
from app.telemetry import init_telemetry


def _warmup_security_runtime() -> None:
    try:
        from app.security.trustmark_bch.bchecc import get_bch
        for t in (3, 4, 5, 8):
            get_bch(t, 137)
        from app.security.trustmark_onnx import get_deep_model
        get_deep_model()
    except Exception:
        pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(run_migrations)
    await asyncio.to_thread(ensure_buckets)
    await asyncio.to_thread(_warmup_security_runtime)
    cleanup = asyncio.create_task(cleanup_loop())
    yield
    cleanup.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await cleanup


app = FastAPI(title="CyberShield Transfer", lifespan=lifespan)
init_telemetry("cst-api", app=app, engine=engine)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # The download page reads the file name and watermark flag from these
    expose_headers=["Content-Disposition", "X-CST-Watermarked", "X-CST-Proof", "X-CST-Provenance", "Retry-After",
                    "X-CST-Download-Counted"],
)

def _propagate_renewed_session_cookie(request: Request, response: Response) -> None:
    renewed = getattr(request.state, "renewed_session_cookie", None)
    if renewed is None:
        return
    cookie_prefix = f"{renewed['key']}="
    raw_cookies = (
        response.headers.getlist("set-cookie")
        if hasattr(response.headers, "getlist")
        else [response.headers.get("set-cookie", "")]
    )
    if not any(h.startswith(cookie_prefix) for h in raw_cookies):
        response.set_cookie(**renewed)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    token = active_request.set(request)
    try:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        _propagate_renewed_session_cookie(request, response)
        return response
    finally:
        active_request.reset(token)

app.include_router(auth_router, prefix="/auth", tags=["auth"])
app.include_router(transfers_router, prefix="/transfers", tags=["transfers"])
app.include_router(sharing_router, prefix="/shares", tags=["sharing"])
app.include_router(forensics_router, prefix="/forensics", tags=["forensics"])
app.include_router(folders_router, prefix="/folders", tags=["folders"])
app.include_router(account_router, prefix="/account", tags=["account"])
app.include_router(admin_router, prefix="/admin", tags=["admin"])

# The commit the running image was built from (backend/Dockerfile, CI build-arg GIT_SHA)
BUILD_SHA = os.environ.get("CST_BUILD_SHA") or "unknown"


@app.get("/health")
def health():
    """Liveness probe: verifies that the web service process is up and accepting HTTP traffic.
    `version` is the image's build commit, which the deploy gate checks on staging."""
    return {"status": "ok", "version": BUILD_SHA}


@app.get("/health/ready")
def readiness(db: Session = Depends(get_db)):
    """Readiness probe: verifies downstream dependencies (PostgreSQL and Redis) are available."""
    redis_ok = keystore.is_healthy()
    try:
        db_ok = bool(db.execute(text("SELECT 1")).scalar())
    except Exception:
        db_ok = False

    is_ready = redis_ok and db_ok
    status_code = status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        content={
            "status": "ready" if is_ready else "degraded",
            "redis": redis_ok,
            "database": db_ok,
        },
        status_code=status_code,
    )