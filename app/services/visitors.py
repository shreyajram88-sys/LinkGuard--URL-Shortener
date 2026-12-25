import hashlib
import re
import secrets
from datetime import UTC, datetime
from urllib.parse import urlsplit

_BOT = re.compile(r"bot|crawl|spider|slurp|preview|facebookexternalhit|whatsapp|curl|wget|python-", re.I)


class VisitorHasher:
    """Daily random salt, never stored, so hashes can't be traced back to an IP."""

    def __init__(self) -> None:
        self._day = None
        self._salt = b""

    def hash(self, client: str, user_agent: str) -> str:
        today = datetime.now(UTC).date()
        if today != self._day:
            self._day, self._salt = today, secrets.token_bytes(32)
        message = f"{client}\n{user_agent}".encode()
        return hashlib.blake2b(message, key=self._salt, digest_size=12).hexdigest()


def is_bot(user_agent: str) -> bool:
    return not user_agent or bool(_BOT.search(user_agent))


def device_type(user_agent: str) -> str:
    agent = user_agent.lower()
    if "ipad" in agent or "tablet" in agent or ("android" in agent and "mobile" not in agent):
        return "tablet"
    return "mobile" if "mobi" in agent else "desktop"


def referrer_host(referrer: str | None) -> str:
    try:
        return (urlsplit(referrer or "").hostname or "direct")[:253]
    except ValueError:
        return "direct"
