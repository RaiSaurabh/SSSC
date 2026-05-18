from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import settings
from app.database import init_db, ping_database
from app.middleware import RequestLifecycleMiddleware
from app.routes.admin_generation import router as admin_generation_router
from app.routes.admin_load_test import router as admin_load_test_router
from app.routes.admit_card import router as admit_card_router
from app.seed import seed_candidates


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

BASE_DIR = Path(__file__).resolve().parent
LOGO_PATH = BASE_DIR.parent / "UP.jpeg"
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    await seed_candidates()
    yield


app = FastAPI(
    title=settings.app_name,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(RequestLifecycleMiddleware)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.include_router(admin_generation_router)
app.include_router(admin_load_test_router)
app.include_router(admit_card_router)


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    if request.url.path == "/":
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


@app.get("/", response_class=HTMLResponse)
async def index(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "app_name": settings.app_name,
            "sample_roll_number": "00801910",
            "sample_date_of_birth": "2000-02-16",
            "website_url": settings.website_url,
            "advertisement_number": settings.advertisement_number,
            "exam_name": settings.exam_name,
            "logo_url": "/branding/upsssc-logo" if LOGO_PATH.exists() else None,
        },
    )


@app.get("/branding/upsssc-logo")
async def branding_logo() -> FileResponse:
    return FileResponse(LOGO_PATH, media_type="image/jpeg")


@app.get("/health")
async def healthcheck() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/health/live")
async def liveness_probe() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/ready")
async def readiness_probe() -> JSONResponse:
    try:
        await ping_database()
    except Exception:
        logging.getLogger("admit_card_app").exception("Database readiness probe failed")
        return JSONResponse(status_code=503, content={"status": "not_ready"})

    return JSONResponse(status_code=200, content={"status": "ready"})


@app.get("/metrics", response_class=PlainTextResponse)
async def metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest().decode("utf-8"), media_type=CONTENT_TYPE_LATEST)
