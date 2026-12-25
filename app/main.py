from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import errors
from app.config import Settings
from app.db import Database
from app.metrics import Metrics
from app.middleware import RequestContextMiddleware
from app.routes import inspect, links, ops, redirect
from app.services.cache import LinkCache
from app.services.clicks import ClickBuffer
from app.services.rate_limit import RateLimiter
from app.services.risk import Assessor, load_assessor
from app.state import Services

VERSION = "0.2.0"
STATIC = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None, assessor: Assessor | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = Database(settings.database_path)
        clicks = ClickBuffer(
            db.insert_clicks, settings.click_queue_size, settings.click_batch_size, settings.click_flush_seconds)
        app.state.services = Services(
            settings=settings, db=db, clicks=clicks,
            cache=LinkCache(settings.cache_size),
            limiter=RateLimiter(settings.rate_limit_per_minute, 60),
            inspect_limiter=RateLimiter(settings.inspect_per_minute, 60),
            password_limiter=RateLimiter(settings.password_attempts_per_minute, 60),
            assessor=assessor or load_assessor(settings.model_dir),
            metrics=Metrics(clicks))
        clicks.start()
        yield
        await clicks.stop()
        db.close()

    app = FastAPI(title="LinkGuard", version=VERSION, lifespan=lifespan, docs_url="/api/docs", redoc_url=None,
                  openapi_url="/api/openapi.json")
    app.add_middleware(RequestContextMiddleware)
    errors.install(app)
    app.include_router(ops.router)
    app.include_router(inspect.router)
    app.include_router(links.router)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/", include_in_schema=False)
    async def home() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.include_router(redirect.router)  # keep last, /{code} matches anything
    return app
