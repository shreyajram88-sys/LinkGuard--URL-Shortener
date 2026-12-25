import asyncio
import hashlib
import hmac
import io
import logging
import secrets
import time
from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlsplit

import segno
from fastapi import APIRouter, Depends, Header, Request, Response

from app.db import CodeTaken, Link
from app.errors import ApiError
from app.schemas import LinkCreate, LinkCreated, LinkStats, LinkSummary, RiskOut, Summary, SummaryRequest
from app.services import codes, passwords
from app.state import Services, check_url, client_of, services

log = logging.getLogger("linkguard.links")
router = APIRouter(prefix="/api/links", tags=["links"])
Shared = Annotated[Services, Depends(services)]

MAX_CODE_ATTEMPTS = 5


def _hash_token(token: str) -> str:
    # tokens are 256 random bits, no need for a slow hash
    return hashlib.sha256(token.encode()).hexdigest()


def _token_matches(token: str, link: Link) -> bool:
    return hmac.compare_digest(_hash_token(token), link.manage_token_hash)


def _timestamp(value: float | None) -> datetime | None:
    return None if value is None else datetime.fromtimestamp(value, UTC)


def _short_url(shared: Services, code: str) -> str:
    return f"{shared.settings.base_url.rstrip('/')}/{code}"


async def _existing_link(code: str, shared: Shared) -> Link:
    link = await asyncio.to_thread(shared.db.get_link, code)
    if link is None:
        raise ApiError(404, "not_found", "No link has that code.")
    return link


async def _owned_link(
    link: Annotated[Link, Depends(_existing_link)], authorization: Annotated[str, Header()] = "",
) -> Link:
    token = authorization.removeprefix("Bearer ")
    if not _token_matches(token, link):
        raise ApiError(401, "unauthorized", "A valid management token is required.",
                       {"WWW-Authenticate": "Bearer"})
    return link


@router.post("", status_code=201)
async def create_link(body: LinkCreate, request: Request, shared: Shared) -> LinkCreated:
    if wait := shared.limiter.retry_after(client_of(request, shared.settings)):
        raise ApiError(429, "rate_limited", f"Too many links created. Try again in {wait} seconds.",
                       {"Retry-After": str(wait)})
    url = check_url(body.original_url, shared.settings)
    try:
        alias = codes.validate_alias(body.alias) if body.alias else None
    except codes.AliasRejected as error:
        raise ApiError(422, "invalid_alias", str(error)) from None
    now = time.time()
    if body.expires_at and body.expires_at.timestamp() <= now:
        raise ApiError(422, "invalid_expiry", "The expiry must be in the future.")

    risk = await asyncio.to_thread(shared.assessor.assess, url)
    shared.metrics.submissions.labels(risk.action).inc()
    if risk.action == "block":
        log.warning("Blocked submission", extra={
            "host": urlsplit(url).hostname, "risk_score": risk.score, "model_version": risk.model_version})
        raise ApiError(422, "url_blocked", "This URL looks like phishing, so it was not shortened.",
                       risk=RiskOut.model_validate(risk).model_dump())

    password_hash = await asyncio.to_thread(passwords.hash_password, body.password) if body.password else None
    token = secrets.token_urlsafe(32)
    for _ in range(1 if alias else MAX_CODE_ATTEMPTS):
        code = alias or codes.generate_code()
        try:
            await asyncio.to_thread(
                shared.db.insert_link,
                code=code, original_url=url, is_custom=alias is not None, created_at=now,
                expires_at=body.expires_at.timestamp() if body.expires_at else None,
                manage_token_hash=_hash_token(token), risk_score=risk.score, risk_action=risk.action,
                risk_reasons=risk.reasons, model_version=risk.model_version,
                password_hash=password_hash, track_clicks=body.track_clicks)
            break
        except CodeTaken:
            if alias:
                raise ApiError(409, "alias_taken", "That alias is already in use.") from None
    else:
        raise ApiError(503, "no_free_code", "Could not generate a free code. Please try again.")

    shared.cache.invalidate(code)  # may be cached as missing
    return LinkCreated(
        code=code, short_url=_short_url(shared, code), original_url=url, created_at=_timestamp(now),
        expires_at=body.expires_at, has_password=password_hash is not None, track_clicks=body.track_clicks,
        manage_token=token, risk=RiskOut.model_validate(risk))


@router.post("/summary")
async def summary(body: SummaryRequest, shared: Shared) -> Summary:
    tokens = {key.code: key.manage_token for key in body.links}
    rows = await asyncio.to_thread(shared.db.get_links_with_clicks, list(tokens))
    now = time.time()
    return Summary(links=[
        LinkSummary(code=link.code, status=link.status(now), clicks=clicks, track_clicks=link.track_clicks)
        for link, clicks in rows if _token_matches(tokens[link.code], link)])


@router.get("/{code}/stats")
async def link_stats(link: Annotated[Link, Depends(_owned_link)], shared: Shared) -> LinkStats:
    stats = await asyncio.to_thread(shared.db.link_stats, link.id)
    return LinkStats(
        code=link.code, original_url=link.original_url, created_at=_timestamp(link.created_at),
        expires_at=_timestamp(link.expires_at), status=link.status(time.time()), **stats)


@router.delete("/{code}", status_code=204)
async def disable_link(link: Annotated[Link, Depends(_owned_link)], shared: Shared) -> None:
    await asyncio.to_thread(shared.db.disable_link, link.id, time.time())
    shared.cache.invalidate(link.code)


@router.get("/{code}/qr")
async def qr_code(link: Annotated[Link, Depends(_existing_link)], shared: Shared) -> Response:
    out = io.BytesIO()
    segno.make(_short_url(shared, link.code), error="m", micro=False).save(
        out, kind="svg", scale=8, border=4, dark="#000", light="#fff")
    return Response(out.getvalue(), media_type="image/svg+xml")
