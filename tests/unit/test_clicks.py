import asyncio

from app.services.clicks import ClickBuffer


def test_stop_flushes_queued_events():
    async def go():
        written = []
        buf = ClickBuffer(written.extend, max_queue=10, batch_size=3, interval=60)
        buf.start()
        for i in range(7):
            assert buf.offer(i)
        await buf.stop()
        assert written == list(range(7))
    asyncio.run(go())


def test_full_queue_drops_and_counts():
    async def go():
        buf = ClickBuffer(lambda b: None, max_queue=1, batch_size=1, interval=60)
        assert buf.offer(1)
        assert not buf.offer(2)
        assert buf.dropped == 1
    asyncio.run(go())


def test_interval_flushes_a_partial_batch():
    async def go():
        written = []
        buf = ClickBuffer(written.extend, max_queue=10, batch_size=100, interval=0.01)
        buf.start()
        buf.offer("x")
        for _ in range(100):
            if written:
                break
            await asyncio.sleep(0.01)
        assert written == ["x"]
        await buf.stop()
    asyncio.run(go())


def test_failed_write_is_retried_without_losing_events():
    async def go():
        written, calls = [], 0

        def flaky(batch):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise OSError("disk busy")
            written.extend(batch)

        buf = ClickBuffer(flaky, max_queue=10, batch_size=5, interval=0.01)
        buf.start()
        buf.offer("x")
        for _ in range(200):
            if written:
                break
            await asyncio.sleep(0.01)
        await buf.stop()
        assert written == ["x"]
    asyncio.run(go())


def test_events_lost_to_a_persistent_failure_are_counted_on_stop():
    async def go():
        def broken(batch):
            raise OSError("disk full")
        buf = ClickBuffer(broken, max_queue=10, batch_size=5, interval=60)
        buf.start()
        buf.offer("x")
        await buf.stop()
        assert buf.dropped == 1
    asyncio.run(go())
