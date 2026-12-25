import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.errors import ApiError
from app.schemas import InspectRequest, RiskOut
from app.state import Services, check_url, client_of, services

router = APIRouter(prefix="/api/inspect", tags=["links"])


@router.post("")
async def inspect_url(
    body: InspectRequest, request: Request, shared: Annotated[Services, Depends(services)],
) -> RiskOut:
    if wait := shared.inspect_limiter.retry_after(client_of(request, shared.settings)):
        raise ApiError(429, "rate_limited", f"Too many checks. Try again in {wait} seconds.",
                       {"Retry-After": str(wait)})
    url = check_url(body.original_url, shared.settings)
    return RiskOut.model_validate(await asyncio.to_thread(shared.assessor.assess, url))
