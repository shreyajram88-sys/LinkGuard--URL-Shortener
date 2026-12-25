import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

MISS: Any = object()


class LinkCache:
    """LRU of links. Unknown codes live separately so scanners can't evict real links."""

    def __init__(self, max_size: int, missing_ttl: float = 30, clock: Callable[[], float] = time.monotonic):
        self._max_size = max_size
        self._missing_ttl = missing_ttl
        self._clock = clock
        self.epoch = 0
        self._links: OrderedDict[str, Any] = OrderedDict()
        self._missing: OrderedDict[str, float] = OrderedDict()

    def get(self, code: str) -> Any:
        """Link, None if known missing, or MISS."""
        if code in self._links:
            self._links.move_to_end(code)
            return self._links[code]
        expires = self._missing.get(code)
        if expires is None:
            return MISS
        if self._clock() >= expires:
            del self._missing[code]
            return MISS
        return None

    def put(self, code: str, link: Any) -> None:
        self._missing.pop(code, None)
        self._store(self._links, code, link)

    def put_missing(self, code: str) -> None:
        self._store(self._missing, code, self._clock() + self._missing_ttl)

    def fill(self, code: str, link: Any, epoch: int) -> None:
        # a delete may have happened while the DB read was running
        if epoch != self.epoch:
            return
        if link is None:
            self.put_missing(code)
        else:
            self.put(code, link)

    def invalidate(self, code: str) -> None:
        self.epoch += 1
        self._links.pop(code, None)
        self._missing.pop(code, None)

    def _store(self, entries: OrderedDict, code: str, value: Any) -> None:
        entries[code] = value
        entries.move_to_end(code)
        if len(entries) > self._max_size:
            entries.popitem(last=False)
