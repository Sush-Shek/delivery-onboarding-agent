"""HTTP API behaviour through the FastAPI test client."""

from __future__ import annotations

from fastapi.testclient import TestClient

PROMPT = "Onboard a Python service called payments-ledger for confidential data"


def test_health_and_headers(client: TestClient) -> None:
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["planner"] == "offline"
    assert r.headers["x-content-type-options"] == "nosniff" and "x-request-id" in r.headers
    assert client.get("/readyz").status_code == 200
    assert "Delivery onboarding agent" in client.get("/").text


def test_full_flow_over_http(client: TestClient) -> None:
    r = client.post("/api/v1/sessions", json={"prompt": PROMPT})
    assert r.status_code == 201
    body = r.json()
    assert body["state"] == "proposed" and body["plan"]["spec"]["name"] == "payments-ledger"
    sid = body["id"]
    assert client.get(f"/api/v1/sessions/{sid}/download").status_code == 409
    r = client.post(f"/api/v1/sessions/{sid}/decision", json={"verdict": "accept"})
    assert r.json()["state"] == "generated"
    r = client.get(f"/api/v1/sessions/{sid}/download")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert client.post(f"/api/v1/sessions/{sid}/publish").status_code == 400


def test_validation_errors(client: TestClient) -> None:
    assert client.post("/api/v1/sessions", json={"prompt": ""}).status_code == 422
    assert client.post("/api/v1/sessions", json={"prompt": "x", "extra": 1}).status_code == 422
    assert client.get("/api/v1/sessions/missing").status_code == 404
    sid = client.post("/api/v1/sessions", json={"prompt": PROMPT}).json()["id"]
    assert (
        client.post(f"/api/v1/sessions/{sid}/decision", json={"verdict": "maybe"}).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/v1/sessions/{sid}/answers", json={"answers": {"language": "python"}}
        ).status_code
        == 409
    )


def test_clarifying_flow_over_http(client: TestClient) -> None:
    body = client.post("/api/v1/sessions", json={"prompt": "I want a new project"}).json()
    assert body["state"] == "clarifying" and body["questions"][0]["key"] == "language"
    body = client.post(
        f"/api/v1/sessions/{body['id']}/answers", json={"answers": {"language": "typescript"}}
    ).json()
    assert body["state"] == "rejected"
