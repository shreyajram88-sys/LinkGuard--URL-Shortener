import asyncio
import re
import time
from html import escape
from typing import Annotated
from urllib.parse import parse_qs, urlsplit

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse

from app.db import Click, Link
from app.services import passwords, visitors
from app.state import Services, client_of, services

router = APIRouter()
_CODE = re.compile(r"[A-Za-z0-9-]{3,32}")
MAX_FORM_BYTES = 2048
_NO_STORE = {"Cache-Control": "no-store"}


def _page(title: str, body: str, status: int) -> HTMLResponse:
    return HTMLResponse(
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<meta name="robots" content="noindex"><title>{title} | LinkGuard</title>'
        f'<link rel="stylesheet" href="/static/styles.css"></head>'
        f'<body><main class="notice"><h1>{title}</h1>{body}</main></body></html>',
        status, _NO_STORE)


def _warning(link: Link) -> HTMLResponse:
    # link to the destination directly: a ?confirm=1 bypass could just be shared instead
    host = escape(urlsplit(link.original_url).hostname or "")
    url = escape(link.original_url)
    reasons = "".join(f"<li>{escape(reason)}</li>" for reason in link.risk_reasons)
    return _page(
        "This link may be unsafe",
        f"<p>It leads to <strong>{host}</strong>, which our automated check flagged. "
        f"The check can be wrong.</p><ul>{reasons}</ul><p class=\"url\">{url}</p>"
        f'<p><a class="button danger" href="{url}" rel="noreferrer nofollow">Continue to {host}</a></p>', 200)


def _password_page(message: str = "", status: int = 200) -> HTMLResponse:
    error = f'<p class="error" role="alert">{message}</p>' if message else ""
    return _page(
        "This link is locked",
        f'<p>Enter its password to see where it goes.</p>{error}<form method="post">'
        f'<label for="password">Password</label>'
        f'<input id="password" name="password" type="password" maxlength="128" required autofocus>'
        f'<button class="button" type="submit">Unlock</button></form>', status)


def _unlocked(link: Link) -> HTMLResponse:
    # a page, not a redirect: the CSP form-action rule stops form posts from redirecting off-site
    url = escape(link.original_url)
    return _page(
        "Unlocked",
        f'<p>This link goes to:</p><p class="url">{url}</p>'
        f'<p><a class="button" href="{url}" rel="noreferrer">Continue</a></p>', 200)


async def _form_password(request: Request) -> str | None:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_FORM_BYTES:
            return None
    return parse_qs(body.decode("utf-8", "replace")).get("password", [""])[0]


async def _record_click(link: Link, request: Request, shared: Services, now: float) -> None:
    if not link.track_clicks:
        return
    agent = request.headers.get("user-agent", "")
    click = Click(
        link_id=link.id, clicked_at=now,
        visitor_hash=shared.visitors.hash(client_of(request, shared.settings), agent),
        device_type=visitors.device_type(agent),
        referrer_host=visitors.referrer_host(request.headers.get("referer")),
        is_bot=visitors.is_bot(agent))
    if shared.settings.click_buffering:
        shared.clicks.offer(click)
    else:
        await asyncio.to_thread(shared.db.insert_clicks, [click])


@router.api_route("/{code}", methods=["GET", "HEAD"], include_in_schema=False)
async def follow(code: str, request: Request, shared: Annotated[Services, Depends(services)]) -> Response:
    link = await shared.find_link(code) if _CODE.fullmatch(code) else None
    now = time.time()
    if link is None:
        shared.metrics.redirects.labels("missing").inc()
        return _page("Link not found", "<p>Check the address, or ask whoever sent it to you.</p>", 404)
    if link.is_gone(now):
        shared.metrics.redirects.labels("gone").inc()
        return _page("Link no longer available", "<p>It expired or was turned off by its owner.</p>", 410)
    if link.password_hash:
        shared.metrics.redirects.labels("locked").inc()
        return _password_page()
    if request.method == "GET":
        await _record_click(link, request, shared, now)
    shared.metrics.redirects.labels(link.risk_action).inc()
    if link.risk_action == "warn":
        return _warning(link)
    # 301s get cached by browsers, which breaks analytics, expiry and disabling
    return Response(status_code=302, headers={"Location": link.original_url, **_NO_STORE})


@router.post("/{code}", include_in_schema=False)
async def unlock(code: str, request: Request, shared: Annotated[Services, Depends(services)]) -> Response:
    link = await shared.find_link(code) if _CODE.fullmatch(code) else None
    now = time.time()
    if link is None or link.is_gone(now) or not link.password_hash:
        return _page("Link not found", "<p>Check the address, or ask whoever sent it to you.</p>", 404)
    if wait := shared.password_limiter.retry_after(f"{code} {client_of(request, shared.settings)}"):
        return _password_page(f"Too many attempts. Try again in {wait} seconds.", 429)
    password = await _form_password(request)
    if password is None:
        return _password_page("That password is too long.", 413)
    if not await asyncio.to_thread(passwords.verify_password, password, link.password_hash):
        return _password_page("That password is wrong.", 403)
    await _record_click(link, request, shared, now)
    shared.metrics.redirects.labels(link.risk_action).inc()
    return _warning(link) if link.risk_action == "warn" else _unlocked(link)
