import sqlite3
import time

FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def unlock(client, link, password):
    return client.post(f"/{link['code']}", content=f"password={password}", headers=FORM)


def test_password_link_asks_before_revealing_the_destination(shorten, client):
    link = shorten(password="open sesame")
    response = client.get(f"/{link['code']}")
    assert response.status_code == 200
    assert "location" not in response.headers
    assert "example.com" not in response.text
    assert 'type="password"' in response.text


def test_wrong_password_is_rejected(shorten, client):
    response = unlock(client, shorten(password="open sesame"), "nope")
    assert response.status_code == 403
    assert "example.com" not in response.text


def test_right_password_reveals_the_destination(shorten, client):
    response = unlock(client, shorten(password="open sesame"), "open+sesame")
    assert response.status_code == 200
    assert 'href="https://example.com/page"' in response.text


def test_password_is_stored_only_as_a_hash(shorten, tmp_path):
    shorten(password="open sesame")
    with sqlite3.connect(tmp_path / "test.db") as db:
        assert "open sesame" not in str(db.execute("SELECT * FROM links").fetchall())


def test_password_guesses_are_rate_limited(make_client):
    client = make_client(password_attempts_per_minute=2)
    link = client.post("/api/links", json={"original_url": "https://example.com", "password": "abcd"}).json()
    assert [unlock(client, link, "x").status_code for _ in range(3)] == [403, 403, 429]


def test_unlocking_a_flagged_link_still_warns(shorten, client):
    link = shorten("https://phish-warn.example/", password="open")
    assert "may be unsafe" in unlock(client, link, "open").text


def test_posting_to_a_link_without_a_password_is_404(shorten, client):
    assert unlock(client, shorten(), "x").status_code == 404


def test_oversized_password_form_is_rejected(shorten, client):
    assert unlock(client, shorten(password="open"), "x" * 5000).status_code == 413


def test_only_unlocked_visits_count_as_clicks(shorten, client):
    link = shorten(password="open")
    agent = {"User-Agent": "Mozilla/5.0"}
    client.get(f"/{link['code']}", headers=agent)
    client.post(f"/{link['code']}", content="password=open", headers=FORM | agent)
    time.sleep(0.1)
    assert summary(client, link)["clicks"] == 1


def test_tracking_can_be_turned_off(shorten, client):
    link = shorten(track_clicks=False)
    client.get(f"/{link['code']}", headers={"User-Agent": "Mozilla/5.0"})
    time.sleep(0.1)
    result = summary(client, link)
    assert (result["clicks"], result["track_clicks"]) == (0, False)


def summary(client, link):
    body = {"links": [{"code": link["code"], "manage_token": link["manage_token"]}]}
    return client.post("/api/links/summary", json=body).json()["links"][0]


def test_summary_skips_links_with_a_bad_token(shorten, client):
    good, other = shorten(), shorten()
    body = {"links": [{"code": good["code"], "manage_token": good["manage_token"]},
                      {"code": other["code"], "manage_token": "wrong"}]}
    assert [row["code"] for row in client.post("/api/links/summary", json=body).json()["links"]] == [good["code"]]


def test_summary_reports_status(shorten, client):
    link = shorten()
    assert summary(client, link)["status"] == "active"
    client.delete(f"/api/links/{link['code']}", headers={"Authorization": f"Bearer {link['manage_token']}"})
    assert summary(client, link)["status"] == "disabled"


def test_inspect_scores_without_saving(client, tmp_path):
    response = client.post("/api/inspect", json={"original_url": "https://phish-warn.example/"})
    assert response.json()["action"] == "warn"
    with sqlite3.connect(tmp_path / "test.db") as db:
        assert db.execute("SELECT count(*) FROM links").fetchone() == (0,)


def test_inspect_rejects_bad_urls_and_is_rate_limited(make_client):
    client = make_client(inspect_per_minute=1)
    assert client.post("/api/inspect", json={"original_url": "nope"}).status_code == 422
    assert client.post("/api/inspect", json={"original_url": "https://example.com"}).status_code == 429


def test_status_reports_average_redirect_time(shorten, client):
    before = client.get("/api/status").json()
    assert before["average_redirect_ms"] is None
    assert before["model_version"] == "fake-1"
    client.get(f"/{shorten()['code']}")
    assert client.get("/api/status").json()["average_redirect_ms"] > 0


def test_database_from_before_these_options_is_upgraded(tmp_path):
    from app.db import Database
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE links (id INTEGER PRIMARY KEY, code TEXT NOT NULL UNIQUE,
            original_url TEXT NOT NULL, is_custom INTEGER NOT NULL, created_at REAL NOT NULL, expires_at REAL,
            disabled_at REAL, manage_token_hash TEXT NOT NULL, risk_score REAL, risk_action TEXT NOT NULL,
            risk_reasons TEXT NOT NULL, model_version TEXT)""")
        db.execute("INSERT INTO links VALUES (1,'old','https://example.com/',0,0,NULL,NULL,'',NULL,'allow','[]',NULL)")
    link = Database(path).get_link("old")
    assert link.track_clicks is True and link.password_hash is None
