import asyncio
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from fastapi import Request

from app.config import Settings
from app.db import Database, Link
from app.errors import ApiError
from app.metrics import Metrics
from app.services.cache import MISS, LinkCache
from app.services.clicks import ClickBuffer
from app.services.rate_limit import RateLimiter, client_key
from app.services.risk import Assessor
from app.services.url_policy import UrlRejected, normalize_url
from app.services.visitors import VisitorHasher


@dataclass
class Services:
    settings: Settings
    db: Database
    cache: LinkCache
    clicks: ClickBuffer
    limiter: RateLimiter
    inspect_limiter: RateLimiter
    password_limiter: RateLimiter
    assessor: Assessor
    metrics: Metrics
    visitors: VisitorHasher = field(default_factory=VisitorHasher)

    async def find_link(self, code: str) -> Link | None:
        link = self.cache.get(code)
        self.metrics.cache.labels("miss" if link is MISS else "hit").inc()
        if link is MISS:
            epoch = self.cache.epoch
            link = await asyncio.to_thread(self.db.get_link, code)
            self.cache.fill(code, link, epoch)
        return link


def services(request: Request) -> Services:
    return request.app.state.services


def client_of(request: Request, settings: Settings) -> str:
    peer = request.client.host if request.client else "unknown"
    return client_key(peer, request.headers.get("x-forwarded-for"), settings.trusted_proxies)


def check_url(url: str, settings: Settings) -> str:
    try:
        return normalize_url(url, {urlsplit(settings.base_url).hostname})
    except UrlRejected as error:
        raise ApiError(422, "invalid_url", str(error)) from None
