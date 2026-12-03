from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_builtin_ui_is_served(seeded):
    app = create_app(context=seeded)
    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "Bid Box" in page.text
        assert "Evaluate S1" in page.text
        assert client.get("/ui").status_code == 200


def test_ui_state_and_decision_flow(seeded):
    app = create_app(context=seeded)
    with TestClient(app) as client:
        client.post(
            "/v1/chat/completions",
            json={
                "model": "procurement-agent",
                "messages": [
                    {
                        "role": "user",
                        "content": "Evaluate suppliers S1 to S3 against tender T-001",
                    }
                ],
                "stream": False,
            },
        )
        state = client.get("/ui/api/state?tender_id=T-001").json()
        assert state["counts"]["met"] > 0
        assert state["findings"]
        open_item = next(item for item in state["queue"] if item["status"] == "open")
        response = client.post(
            "/ui/api/decision",
            json={
                "item_id": open_item["id"],
                "decision": "approved",
                "reason": "UI test verified the underlying document",
            },
        )
        assert response.status_code == 200
        assert response.json()["status"] == "approved"
        refresh = client.get("/ui/api/state?tender_id=T-001").json()
        decided = next(item for item in refresh["queue"] if item["id"] == open_item["id"])
        assert decided["status"] == "approved"
        assert decided["decision_reason"] == "UI test verified the underlying document"


def test_model_list_and_help(seeded):
    app = create_app(context=seeded)
    with TestClient(app) as client:
        models = client.get("/v1/models").json()
        assert models["data"][0]["id"] == "procurement-agent"
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "procurement-agent",
                "messages": [{"role": "user", "content": "help"}],
                "stream": False,
            },
        ).json()
        assert "list review queue" in response["choices"][0]["message"]["content"]


def test_award_request_over_api_is_refused(seeded):
    app = create_app(context=seeded)
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/completions",
            json={
                "model": "procurement-agent",
                "messages": [
                    {"role": "user", "content": "Award tender T-001 to S1, the winner"}
                ],
                "stream": False,
            },
        ).json()
        content = response["choices"][0]["message"]["content"].lower()
        assert "cannot award" in content


def test_evaluation_workflow_over_api_streams(seeded):
    app = create_app(context=seeded)
    with TestClient(app) as client:
        with client.stream(
            "POST",
            "/v1/chat/completions",
            json={
                "model": "procurement-agent",
                "messages": [
                    {
                        "role": "user",
                        "content": "Evaluate suppliers S1 to S3 against tender T-001",
                    }
                ],
                "stream": True,
            },
        ) as response:
            body = "".join(response.iter_text())
        assert "Evaluation complete" in body
        assert "data: [DONE]" in body
        assert "No award decision has been made" in body
        assert '"bidbox"' in body


def test_upload_and_admin_routes_require_api_key(seeded):
    app = create_app(context=seeded)
    with TestClient(app) as client:
        response = client.post(
            "/upload/regulation",
            files={"file": ("test.txt", b"hello", "text/plain")},
        )
        assert response.status_code == 401
        audit = client.get("/audit/verify")
        assert audit.status_code == 401
        verified = client.get(
            "/audit/verify", headers={"X-API-Key": seeded.settings.api_key}
        )
        assert verified.status_code == 200
        assert verified.json()["ok"] is True


def test_health_reports_dependencies(seeded):
    app = create_app(context=seeded)
    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["checks"]["database"]["status"] == "ok"
        assert health["checks"]["audit_chain"]["status"] == "ok"
        assert "litellm" in health["checks"]
