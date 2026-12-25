import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from app.services import codes


def auth(link):
    return {"Authorization": f"Bearer {link['manage_token']}"}


def test_create_returns_short_url_and_risk(shorten):
    link = shorten("https://Example.com")
    assert link["short_url"] == f"http://lnk.example/{link['code']}"
    assert link["original_url"] == "https://example.com/"
    assert link["risk"] == {"score": 0.01, "action": "allow", "reasons": [], "model_version": "fake-1"}


def test_manage_token_is_stored_only_as_a_hash(shorten, tmp_path):
    token = shorten()["manage_token"]
    with sqlite3.connect(tmp_path / "test.db") as db:
        assert token not in str(db.execute("SELECT * FROM links").fetchall())


def test_invalid_url_gives_422_with_readable_message(client):
    response = client.post("/api/links", json={"original_url": "javascript:alert(1)"})
    assert response.status_code == 422
    assert response.json()["error"] == {
        "code": "invalid_url", "message": "The URL must start with http:// or https://."}


def test_missing_field_uses_the_same_error_shape(client):
    response = client.post("/api/links", json={})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"


def test_custom_alias(shorten, client):
    assert shorten(alias="My-Portfolio")["code"] == "my-portfolio"
    assert client.get("/my-portfolio").status_code == 302


def test_taken_alias_gives_409(shorten, client):
    shorten(alias="taken")
    response = client.post("/api/links", json={"original_url": "https://example.com", "alias": "taken"})
    assert response.status_code == 409


def test_concurrent_requests_for_one_alias_have_one_winner(client):
    def post(_):
        return client.post("/api/links", json={"original_url": "https://example.com", "alias": "race"}).status_code
    with ThreadPoolExecutor(8) as pool:
        statuses = sorted(pool.map(post, range(16)))
    assert statuses == [201] + [409] * 15


def test_generated_code_collision_is_retried(client, shorten, monkeypatch):
    sequence = iter(["aaaaaaa", "aaaaaaa", "bbbbbbb"])
    monkeypatch.setattr(codes, "generate_code", lambda: next(sequence))
    assert shorten()["code"] == "aaaaaaa"
    assert shorten()["code"] == "bbbbbbb"


def test_past_expiry_is_rejected(client):
    past = (datetime.now(UTC) - timedelta(minutes=1)).isoformat()
    response = client.post("/api/links", json={"original_url": "https://example.com", "expires_at": past})
    assert response.status_code == 422


def test_blocked_url_is_not_stored(client, tmp_path):
    response = client.post("/api/links", json={"original_url": "https://phish-block.example"})
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "url_blocked"
    assert error["risk"]["reasons"] == ["Looks like phishing"]
    with sqlite3.connect(tmp_path / "test.db") as db:
        assert db.execute("SELECT count(*) FROM links").fetchone() == (0,)


def test_without_a_model_links_are_marked_unscored(make_client):
    from app.services.risk import UnscoredAssessor
    client = make_client(assessor=UnscoredAssessor())
    risk = client.post("/api/links", json={"original_url": "https://example.com"}).json()["risk"]
    assert risk == {"score": None, "action": "allow", "reasons": [], "model_version": None}


def test_rate_limit_gives_429_with_retry_after(make_client):
    client = make_client(rate_limit_per_minute=2)
    body = {"original_url": "https://example.com"}
    assert [client.post("/api/links", json=body).status_code for _ in range(3)] == [201, 201, 429]
    assert int(client.post("/api/links", json=body).headers["retry-after"]) > 0


def test_spoofed_forwarded_header_does_not_bypass_rate_limit(make_client):
    client = make_client(rate_limit_per_minute=1)
    statuses = [client.post("/api/links", json={"original_url": "https://example.com"},
                            headers={"X-Forwarded-For": f"1.1.1.{i}"}).status_code for i in range(2)]
    assert statuses == [201, 429]


def test_stats_require_the_right_token(shorten, client):
    link, other = shorten(), shorten()
    url = f"/api/links/{link['code']}/stats"
    assert client.get(url).status_code == 401
    assert client.get(url, headers=auth(other)).status_code == 401
    assert client.get(url, headers=auth(link)).status_code == 200


def test_disable_stops_redirects_even_when_cached(shorten, client):
    link = shorten()
    assert client.get(f"/{link['code']}").status_code == 302
    assert client.delete(f"/api/links/{link['code']}").status_code == 401
    assert client.delete(f"/api/links/{link['code']}", headers=auth(link)).status_code == 204
    assert client.get(f"/{link['code']}").status_code == 410


def test_qr_code_is_svg(shorten, client):
    response = client.get(f"/api/links/{shorten()['code']}/qr")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert b"<svg" in response.content


def test_qr_for_unknown_link_is_404(client):
    assert client.get("/api/links/nothere/qr").status_code == 404
