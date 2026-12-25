import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.services.risk import Risk


class FakeAssessor:
    version = "fake-1"

    def assess(self, url):
        if "phish-block" in url:
            return Risk(0.99, "block", ["Looks like phishing"], self.version)
        if "phish-warn" in url:
            return Risk(0.7, "warn", ["Unusual <domain>"], self.version)
        return Risk(0.01, "allow", [], self.version)


@pytest.fixture
def make_client(tmp_path):
    opened = []

    def make(assessor=None, **overrides):
        values = {
            "database_path": tmp_path / "test.db", "base_url": "http://lnk.example",
            "rate_limit_per_minute": 1000, "click_flush_seconds": 0.01, "model_dir": tmp_path / "none",
        } | overrides
        app = create_app(Settings(_env_file=None, **values), assessor=assessor or FakeAssessor())
        client = TestClient(app, base_url="http://lnk.example", follow_redirects=False,
                            client=("127.0.0.1", 5000))
        client.__enter__()
        opened.append(client)
        return client

    yield make
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()


@pytest.fixture
def shorten(client):
    def _shorten(url="https://example.com/page", **body):
        response = client.post("/api/links", json={"original_url": url, **body})
        assert response.status_code == 201, response.text
        return response.json()
    return _shorten
