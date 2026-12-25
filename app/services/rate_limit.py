import ipaddress
import math
import time
from collections import OrderedDict
from collections.abc import Callable


def client_key(peer: str, forwarded_for: str | None, trusted_proxies: int) -> str:
    # clients can forge everything left of what our own proxies append
    address = peer
    if trusted_proxies and forwarded_for:
        hops = [hop.strip() for hop in forwarded_for.split(",")]
        if len(hops) >= trusted_proxies:
            address = hops[-trusted_proxies]
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return peer
    if ip.version == 6:
        # one subscriber usually has a whole /64
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)


class RateLimiter:
    def __init__(self, capacity: int, window_seconds: float, max_clients: int = 10_000,
                 clock: Callable[[], float] = time.monotonic):
        self._capacity = capacity
        self._rate = capacity / window_seconds
        self._max_clients = max_clients
        self._clock = clock
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._buckets)

    def retry_after(self, key: str) -> int:
        """0 if allowed, otherwise seconds to wait."""
        now = self._clock()
        tokens, updated = self._buckets.get(key, (self._capacity, now))
        tokens = min(self._capacity, tokens + (now - updated) * self._rate)
        allowed = tokens >= 1
        self._buckets[key] = (tokens - 1 if allowed else tokens, now)
        self._buckets.move_to_end(key)
        if len(self._buckets) > self._max_clients:
            self._buckets.popitem(last=False)
        return 0 if allowed else math.ceil((1 - tokens) / self._rate)
