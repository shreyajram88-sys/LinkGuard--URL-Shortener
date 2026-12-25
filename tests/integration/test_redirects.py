import time
from datetime import UTC, datetime, timedelta

CHROME = "Mozilla/5.0 (Windows NT 10.0) Chrome/140"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148"


def stats(client, link, clicks=None):
    # clicks are buffered, so poll until they show up
    for _ in range(200):
        data = client.get(f"/api/links/{link['code']}/stats",
                          headers={"Authorization": f"Bearer {link['manage_token']}"}).json()
        if clicks is None or data["clicks"] + data["bot_clicks"] >= clicks:
            return data
        time.sleep(0.01)
    raise AssertionError(f"clicks never arrived: {data}")


def test_redirect_is_302_and_uncacheable(shorten, client):
    response = client.get(f"/{shorten()['code']}")
    assert response.status_code == 302
    assert response.headers["location"] == "https://example.com/page"
    assert response.headers["cache-control"] == "no-store"


def test_unknown_code_is_404_even_if_created_later(client, shorten):
    assert client.get("/later").status_code == 404
    shorten(alias="later")
    assert client.get("/later").status_code == 302


def test_link_expires_while_cached(shorten, client):
    link = shorten(expires_at=(datetime.now(UTC) + timedelta(seconds=0.4)).isoformat())
    assert client.get(f"/{link['code']}").status_code == 302
    time.sleep(0.45)
    assert client.get(f"/{link['code']}").status_code == 410


def test_risky_link_shows_escaped_warning_instead_of_redirecting(shorten, client):
    link = shorten("https://phish-warn.example/a?x=1&y=2")
    response = client.get(f"/{link['code']}")
    assert response.status_code == 200
    assert "location" not in response.headers
    assert "phish-warn.example" in response.text
    assert "Unusual &lt;domain&gt;" in response.text
    assert 'href="https://phish-warn.example/a?x=1&amp;y=2"' in response.text


def test_clicks_are_recorded_with_device_and_referrer(shorten, client):
    link = shorten()
    path = f"/{link['code']}"
    client.get(path, headers={"User-Agent": CHROME, "Referer": "https://News.example/post?id=1"})
    client.get(path, headers={"User-Agent": CHROME})
    client.get(path, headers={"User-Agent": IPHONE})
    data = stats(client, link, 3)
    assert data["clicks"] == 3
    assert data["daily_unique_visitors"] == 2
    assert data["devices"] == {"desktop": 2, "mobile": 1}
    assert data["referrers"] == {"news.example": 1, "direct": 2}
    assert sum(day["clicks"] for day in data["by_day"]) == 3


def test_bots_are_counted_separately(shorten, client):
    link = shorten()
    client.get(f"/{link['code']}", headers={"User-Agent": "Googlebot/2.1"})
    data = stats(client, link, 1)
    assert (data["clicks"], data["bot_clicks"]) == (0, 1)


def test_head_redirects_without_counting(shorten, client):
    link = shorten()
    assert client.head(f"/{link['code']}").status_code == 302
    client.get(f"/{link['code']}", headers={"User-Agent": CHROME})
    assert stats(client, link, 1)["clicks"] == 1


def test_raw_ip_and_user_agent_are_never_stored(shorten, client, tmp_path):
    link = shorten()
    client.get(f"/{link['code']}", headers={"User-Agent": CHROME})
    stats(client, link, 1)
    import sqlite3
    with sqlite3.connect(tmp_path / "test.db") as db:
        rows = str(db.execute("SELECT * FROM click_events").fetchall())
    assert "127.0.0.1" not in rows and "Chrome" not in rows


def test_clicks_work_without_buffering(make_client):
    client = make_client(click_buffering=False)
    link = client.post("/api/links", json={"original_url": "https://example.com"}).json()
    client.get(f"/{link['code']}", headers={"User-Agent": CHROME})
    assert stats(client, link)["clicks"] == 1


def test_data_survives_restart(make_client):
    first = make_client()
    link = first.post("/api/links", json={"original_url": "https://example.com"}).json()
    first.get(f"/{link['code']}", headers={"User-Agent": CHROME})
    first.__exit__(None, None, None)
    first.__enter__()
    assert stats(first, link)["clicks"] == 1
