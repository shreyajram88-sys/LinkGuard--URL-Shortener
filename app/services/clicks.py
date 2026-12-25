import asyncio
import logging
from collections import deque
from collections.abc import Callable
from typing import Any

log = logging.getLogger("linkguard.clicks")


class ClickBuffer:
    """Batches click writes. A hard crash loses whatever is still queued."""

    def __init__(self, write: Callable[[list[Any]], None], max_queue: int, batch_size: int, interval: float):
        self._write = write
        self._max_queue = max_queue
        self._batch_size = batch_size
        self._interval = interval
        self._queue: deque[Any] = deque()
        self._wake = asyncio.Event()
        self._stopping = False
        self._task: asyncio.Task | None = None
        self.dropped = 0

    def __len__(self) -> int:
        return len(self._queue)

    def offer(self, event: Any) -> bool:
        if len(self._queue) >= self._max_queue:
            self.dropped += 1
            return False
        self._queue.append(event)
        if len(self._queue) >= self._batch_size:
            self._wake.set()
        return True

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._task:
            await self._task
        await self._flush()
        if self._queue:
            log.error("Dropping unsaved clicks at shutdown", extra={"count": len(self._queue)})
            self.dropped += len(self._queue)
            self._queue.clear()

    async def _run(self) -> None:
        while not self._stopping:
            try:
                await asyncio.wait_for(self._wake.wait(), self._interval)
            except TimeoutError:
                pass
            self._wake.clear()
            if not await self._flush() and not self._stopping:
                await asyncio.sleep(self._interval)

    async def _flush(self) -> bool:
        while self._queue:
            batch = [self._queue[i] for i in range(min(self._batch_size, len(self._queue)))]
            try:
                await asyncio.to_thread(self._write, batch)
            except Exception:
                log.exception("Click batch write failed; it will be retried")
                return False
            # only dequeue once saved
            for _ in batch:
                self._queue.popleft()
        return True
