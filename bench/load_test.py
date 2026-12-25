"""Redirect benchmark: python -m bench.load_test

Runs the real server with the cache and click buffer switched on and off.
Latency is measured at a fixed request rate from the time each request was due,
so a stalled server can't hide its slow responses. Throughput uses a fixed number
of connections that send as fast as they can. Each figure is the median of all
rounds. Close other programs first, background load shows up in p99.
"""
import argparse
import asyncio
import json
import os
import platform
import random
import shutil
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from app.db import Database

ROOT = Path(__file__).resolve().parent.parent
LINKS = 2000
VARIANTS = {
    "no cache, direct writes": (0, False),
    "cache only": (10_000, False),
    "buffered writes only": (0, True),
    "cache + buffered writes": (10_000, True),
}


def seed(path):
    db = Database(path)
    for n in range(LINKS):
        db.insert_link(code=f"bench{n}", original_url=f"https://example.com/{n}", is_custom=False,
                       created_at=time.time(), manage_token_hash="", risk_action="allow", risk_reasons=[])
    db.close()


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(path, cache_size, buffering):
    port = free_port()
    env = os.environ | {
        "PORT": str(port), "HOST": "127.0.0.1", "LINKGUARD_DATABASE_PATH": str(path),
        "LINKGUARD_CACHE_SIZE": str(cache_size), "LINKGUARD_CLICK_BUFFERING": str(buffering),
    }
    server = subprocess.Popen([sys.executable, "-m", "app"], cwd=ROOT, env=env, stdout=subprocess.DEVNULL)
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/readyz", timeout=1).close()
            return server, port
        except OSError:
            time.sleep(0.1)
    server.kill()
    raise RuntimeError("server did not start")


class Client:
    # raw sockets: a full HTTP client library would be slower than the server under test
    def __init__(self, port):
        self.port = port
        self.sent = 0
        # a few links get most of the traffic
        self.codes = random.Random(1).choices(range(LINKS), [1 / (n + 1) for n in range(LINKS)], k=20_000)

    async def connect(self):
        return await asyncio.open_connection("127.0.0.1", self.port)

    async def get(self, connection):
        reader, writer = connection
        code = self.codes[self.sent % len(self.codes)]
        self.sent += 1
        writer.write(f"GET /bench{code} HTTP/1.1\r\nHost: localhost\r\nUser-Agent: Mozilla/5.0\r\n\r\n".encode())
        response = await reader.readuntil(b"\r\n\r\n")
        if not response.startswith(b"HTTP/1.1 302"):
            raise RuntimeError(response[:200])

    async def fixed_rate(self, rate, seconds):
        idle = [await self.connect() for _ in range(32)]
        latencies, tasks = [], set()

        async def one(due):
            connection = idle.pop() if idle else await self.connect()
            await self.get(connection)
            latencies.append((time.perf_counter() - due) * 1000)
            idle.append(connection)

        start = time.perf_counter()
        for n in range(int(rate * seconds)):
            due = start + n / rate
            # spin instead of sleeping: asyncio timers are only ~15 ms accurate on Windows
            while time.perf_counter() < due:
                await asyncio.sleep(0)
            task = asyncio.create_task(one(due))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        await asyncio.gather(*tasks)
        for _, writer in idle:
            writer.close()
        return latencies

    async def flat_out(self, connections, seconds):
        before = self.sent
        end = time.perf_counter() + seconds

        async def worker():
            connection = await self.connect()
            while time.perf_counter() < end:
                await self.get(connection)
            connection[1].close()

        start = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(connections)))
        return (self.sent - before) / (time.perf_counter() - start)


async def measure(client, args):
    await client.fixed_rate(args.rate, 0.5)  # warm-up
    latencies = await client.fixed_rate(args.rate, args.seconds)
    return latencies, await client.flat_out(args.connections, args.seconds)


def saved_clicks(path, expected):
    db = sqlite3.connect(path)
    try:
        for _ in range(50):
            count = db.execute("SELECT count(*) FROM click_events").fetchone()[0]
            if count >= expected:
                break
            time.sleep(0.1)
        return count
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rate", type=int, default=500, help="requests per second for the latency test")
    parser.add_argument("--connections", type=int, default=32)
    parser.add_argument("--seconds", type=float, default=1.5, help="length of each measurement")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--out", type=Path, default=ROOT / "bench" / "results" / "latest.json")
    args = parser.parse_args()

    runs = {name: {"p50": [], "p95": [], "p99": [], "rps": [], "sent": 0, "saved": 0} for name in VARIANTS}
    template = Path(tempfile.mkdtemp()) / "seed.db"
    seed(template)
    for round_number in range(args.rounds):
        # reverse every other round so background load doesn't always hit the same variant
        order = list(VARIANTS.items())[::-1 if round_number % 2 else 1]
        for name, (cache_size, buffering) in order:
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
                path = Path(folder) / "bench.db"
                shutil.copy(template, path)
                server, port = start_server(path, cache_size, buffering)
                try:
                    client = Client(port)
                    latencies, throughput = asyncio.run(measure(client, args))
                    run = runs[name]
                    cuts = statistics.quantiles(latencies, n=100)
                    for key, value in (("p50", cuts[49]), ("p95", cuts[94]), ("p99", cuts[98])):
                        run[key].append(round(value, 2))
                    run["rps"].append(round(throughput))
                    run["sent"] += client.sent
                    run["saved"] += saved_clicks(path, client.sent)
                finally:
                    server.terminate()
                    server.wait()
    shutil.rmtree(template.parent)

    results = {}
    print(f"{'variant':<26}{'p50 ms':>8}{'p95 ms':>8}{'p99 ms':>8}{'req/s':>8}  clicks saved")
    for name, run in runs.items():
        medians = {key: statistics.median(run[key]) for key in ("p50", "p95", "p99", "rps")}
        results[name] = {"median": medians, "rounds": run}
        print(f"{name:<26}{medians['p50']:>8}{medians['p95']:>8}{medians['p99']:>8}{medians['rps']:>8}"
              f"  {run['saved']}/{run['sent']}")
    report = {
        "setup": {"python": platform.python_version(), "os": platform.platform(),
                  "cpu": platform.processor(), "network": "localhost, client on the same machine",
                  "rate_rps": args.rate, "connections": args.connections,
                  "seconds": args.seconds, "rounds": args.rounds},
        "results": results,
    }
    args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
