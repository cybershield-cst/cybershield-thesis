import asyncio
import contextlib
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.db import engine
from app.maintenance import cleanup_loop
from app.migrations import run_migrations
from app.modules.account.router import router as account_router
from app.modules.admin.router import router as admin_router
from app.modules.auth.router import router as auth_router
from app.modules.folders.router import router as folders_router
from app.modules.forensics.router import router as forensics_router
from app.modules.sharing.router import router as sharing_router
from app.modules.transfers.router import router as transfers_router
from app.storage import ensure_buckets
from app.telemetry import init_telemetry


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(run_migrations)
    await asyncio.to_thread(ensure_buckets)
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
    expose_headers=["Content-Disposition", "X-CST-Watermarked", "X-CST-Proof", "X-CST-Provenance", "Retry-After"],
)

@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response

app.include_router(auth_router, prefix="/auth", tags=["auth"])
app.include_router(transfers_router, prefix="/transfers", tags=["transfers"])
app.include_router(sharing_router, prefix="/shares", tags=["sharing"])
app.include_router(forensics_router, prefix="/forensics", tags=["forensics"])
app.include_router(folders_router, prefix="/folders", tags=["folders"])
app.include_router(account_router, prefix="/account", tags=["account"])
app.include_router(admin_router, prefix="/admin", tags=["admin"])

@app.get("/health")
def health():
    return {"status": "ok"}