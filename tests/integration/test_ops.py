import json
import logging

from fastapi.testclient import TestClient


def test_health_and_readiness(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").json() == {"status": "ok", "model_version": "fake-1"}


def test_home_page_has_security_headers(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_metrics_use_route_templates_not_raw_paths(client, shorten):
    code = shorten()["code"]
    client.get(f"/{code}")
    client.get(f"/{code}")
    body = client.get("/metrics").text
    assert 'linkguard_redirects_total{outcome="allow"} 2.0' in body
    assert 'linkguard_cache_lookups_total{result="hit"} 1.0' in body
    assert 'route="/{code}"' in body
    assert code not in body


def test_metrics_are_hidden_from_remote_clients_without_a_token(client):
    remote = TestClient(client.app, client=("9.9.9.9", 1))
    assert remote.get("/metrics").status_code == 404


def test_metrics_token(make_client):
    client = make_client(metrics_token="test-token")
    assert client.get("/metrics").status_code == 404
    assert client.get("/metrics", headers={"Authorization": "Bearer test-token"}).status_code == 200


def test_request_id_is_returned_and_logged_as_json(client, caplog):
    from app.logs import JsonFormatter
    with caplog.at_level(logging.INFO, logger="linkguard"):
        request_id = client.get("/healthz").headers["x-request-id"]
    record = next(r for r in caplog.records if getattr(r, "request_id", None) == request_id)
    line = json.loads(JsonFormatter().format(record))
    assert (line["route"], line["status"]) == ("/healthz", 200)
