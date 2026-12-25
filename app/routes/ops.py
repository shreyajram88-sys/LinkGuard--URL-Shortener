import asyncio
import hmac
import ipaddress
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.errors import ApiError
from app.state import Services, services

router = APIRouter(tags=["operations"])
Shared = Annotated[Services, Depends(services)]


@router.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(shared: Shared) -> dict:
    try:
        await asyncio.to_thread(shared.db.ping)
    except Exception:
        raise ApiError(503, "not_ready", "The database is unavailable.") from None
    return {"status": "ok", "model_version": shared.assessor.version}


@router.get("/api/status")
async def status(request: Request, shared: Shared) -> dict:
    return {"version": request.app.version, "model_version": shared.assessor.version,
            "average_redirect_ms": shared.metrics.average_redirect_ms()}


def _may_read_metrics(request: Request, token: str | None) -> bool:
    if token:
        given = request.headers.get("authorization", "")
        return hmac.compare_digest(given.encode(), f"Bearer {token}".encode())
    try:
        return ipaddress.ip_address(request.client.host).is_loopback
    except (AttributeError, ValueError):
        return False


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request, shared: Shared) -> Response:
    if not _may_read_metrics(request, shared.settings.metrics_token):
        raise ApiError(404, "not_found", "Not found.")
    return Response(generate_latest(shared.metrics.registry), headers={"Content-Type": CONTENT_TYPE_LATEST})
