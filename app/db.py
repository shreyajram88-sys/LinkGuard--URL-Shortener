import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
    id                INTEGER PRIMARY KEY,
    code              TEXT NOT NULL UNIQUE,
    original_url      TEXT NOT NULL,
    is_custom         INTEGER NOT NULL,
    created_at        REAL NOT NULL,
    expires_at        REAL,
    disabled_at       REAL,
    manage_token_hash TEXT NOT NULL,
    risk_score        REAL,
    risk_action       TEXT NOT NULL CHECK (risk_action IN ('allow', 'warn')),
    risk_reasons      TEXT NOT NULL,
    model_version     TEXT,
    password_hash     TEXT,
    track_clicks      INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS click_events (
    id            INTEGER PRIMARY KEY,
    link_id       INTEGER NOT NULL REFERENCES links(id),
    clicked_at    REAL NOT NULL,
    visitor_hash  TEXT NOT NULL,
    device_type   TEXT NOT NULL,
    referrer_host TEXT NOT NULL,
    is_bot        INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS click_events_by_link ON click_events (link_id, clicked_at);
"""


ADDED_COLUMNS = {
    "password_hash": "TEXT",
    "track_clicks": "INTEGER NOT NULL DEFAULT 1",
}


class CodeTaken(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Link:
    id: int
    code: str
    original_url: str
    is_custom: bool
    created_at: float
    expires_at: float | None
    disabled_at: float | None
    manage_token_hash: str
    risk_score: float | None
    risk_action: str
    risk_reasons: list[str]
    model_version: str | None
    password_hash: str | None
    track_clicks: bool

    def status(self, now: float) -> str:
        if self.disabled_at is not None:
            return "disabled"
        return "expired" if self.is_gone(now) else "active"

    def is_gone(self, now: float) -> bool:
        return self.disabled_at is not None or (self.expires_at is not None and now >= self.expires_at)


@dataclass(frozen=True, slots=True)
class Click:
    link_id: int
    clicked_at: float
    visitor_hash: str
    device_type: str
    referrer_host: str
    is_bot: bool


class Database:
    """Single connection behind a lock. Calls block, so run them in a thread."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, timeout=5)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(SCHEMA)
        existing = {row["name"] for row in self._db.execute("PRAGMA table_info(links)")}
        for name, definition in ADDED_COLUMNS.items():
            if name not in existing:
                self._db.execute(f"ALTER TABLE links ADD COLUMN {name} {definition}")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def ping(self) -> None:
        with self._lock:
            self._db.execute("SELECT 1 FROM links LIMIT 1").fetchone()

    def insert_link(self, **values: Any) -> None:
        values["risk_reasons"] = json.dumps(values["risk_reasons"])
        columns = ", ".join(values)
        marks = ", ".join("?" * len(values))
        try:
            with self._lock, self._db:
                self._db.execute(f"INSERT INTO links ({columns}) VALUES ({marks})", tuple(values.values()))
        except sqlite3.IntegrityError as error:
            if error.sqlite_errorname == "SQLITE_CONSTRAINT_UNIQUE":
                raise CodeTaken from None
            raise

    def get_link(self, code: str) -> Link | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM links WHERE code = ?", (code,)).fetchone()
        if row is None:
            return None
        return Link(**{**dict(row), "is_custom": bool(row["is_custom"]),
                       "track_clicks": bool(row["track_clicks"]),
                       "risk_reasons": json.loads(row["risk_reasons"])})

    def get_links_with_clicks(self, codes: list[str]) -> list[tuple[Link, int]]:
        found = [link for code in codes if (link := self.get_link(code))]
        with self._lock:
            return [(link, self._db.execute(
                "SELECT count(*) FROM click_events WHERE link_id = ? AND is_bot = 0", (link.id,)).fetchone()[0])
                for link in found]

    def disable_link(self, link_id: int, now: float) -> None:
        with self._lock, self._db:
            self._db.execute(
                "UPDATE links SET disabled_at = ? WHERE id = ? AND disabled_at IS NULL", (now, link_id))

    def insert_clicks(self, clicks: list[Click]) -> None:
        rows = [(c.link_id, c.clicked_at, c.visitor_hash, c.device_type, c.referrer_host, c.is_bot)
                for c in clicks]
        with self._lock, self._db:
            self._db.executemany(
                "INSERT INTO click_events (link_id, clicked_at, visitor_hash, device_type, referrer_host, is_bot)"
                " VALUES (?, ?, ?, ?, ?, ?)", rows)

    def link_stats(self, link_id: int, days: int = 14) -> dict[str, Any]:
        today = datetime.now(UTC).date()
        dates = [(today - timedelta(days=n)).isoformat() for n in reversed(range(days))]
        human = "FROM click_events WHERE link_id = ? AND is_bot = 0"
        with self._lock:
            clicks, visitors = self._db.execute(
                f"SELECT count(*), count(DISTINCT visitor_hash) {human}", (link_id,)).fetchone()
            bots = self._db.execute(
                "SELECT count(*) FROM click_events WHERE link_id = ? AND is_bot = 1", (link_id,)).fetchone()[0]
            by_day = dict(self._db.execute(
                f"SELECT date(clicked_at, 'unixepoch') AS day, count(*) {human} AND day >= ? GROUP BY day",
                (link_id, dates[0])).fetchall())
            devices = dict(self._db.execute(
                f"SELECT device_type, count(*) {human} GROUP BY 1 ORDER BY 2 DESC", (link_id,)).fetchall())
            referrers = dict(self._db.execute(
                f"SELECT referrer_host, count(*) {human} GROUP BY 1 ORDER BY 2 DESC LIMIT 10",
                (link_id,)).fetchall())
        return {
            "clicks": clicks,
            "bot_clicks": bots,
            "daily_unique_visitors": visitors,
            "by_day": [{"date": day, "clicks": by_day.get(day, 0)} for day in dates],
            "devices": devices,
            "referrers": referrers,
        }
