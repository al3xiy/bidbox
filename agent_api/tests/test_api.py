from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_builtin_ui_is_served(seeded):
    app = create_app(context=seeded)
    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "Bid Box" in page.text
        assert "Upload a tender" in page.text
        assert "Evaluate suppliers" in page.text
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


def test_ui_upload_tender_supplier_and_regulation(context):
    app = create_app(context=context)
    tender_text = b"""# Uploaded tender T-900

## R1 Tax Compliance Certificate

The tenderer shall submit a valid tax compliance certificate.

## R2 Business Registration Certificate

The tenderer shall submit a business registration certificate.
"""
    with TestClient(app) as client:
        tender = client.post(
            "/ui/api/tenders",
            data={"tender_id": "T-900", "title": "Uploaded Test Tender"},
            files={"file": ("tender.txt", tender_text, "text/plain")},
        )
        assert tender.status_code == 200, tender.text
        assert tender.json()["tender"]["id"] == "T-900"

        duplicate = client.post(
            "/ui/api/tenders",
            data={"tender_id": "T-900", "title": "Duplicate"},
            files={"file": ("tender.txt", tender_text, "text/plain")},
        )
        assert duplicate.status_code == 409

        supplier_text = (
            b"Tax Compliance Certificate\n"
            b"Certificate number: SYN-TAX-900\n"
            b"Valid until: 2027-12-31\n"
        )
        supplier = client.post(
            "/ui/api/suppliers",
            data={"tender_id": "T-900", "name": "Example Water Systems Ltd"},
            files=[("files", ("supplier.txt", supplier_text, "text/plain"))],
        )
        assert supplier.status_code == 200, supplier.text
        assert supplier.json()["supplier"]["label"] == "S1"
        assert supplier.json()["documents"]

        regulation_text = (
            b"# Uploaded Regulation\n\n## Section 1\n\n"
            b"A valid tax compliance certificate is required.\n"
        )
        regulation = client.post(
            "/ui/api/regulations",
            data={"title": "Uploaded Regulation Fixture"},
            files={"file": ("regulation.txt", regulation_text, "text/plain")},
        )
        assert regulation.status_code == 200, regulation.text
        assert regulation.json()["passages"] >= 1

        state = client.get("/ui/api/state?tender_id=T-900").json()
        assert state["tender"]["id"] == "T-900"
        assert len(state["suppliers"]) == 1


def test_ui_upload_rejects_bad_file_types_and_duplicate_supplier_documents(context):
    app = create_app(context=context)
    with TestClient(app) as client:
        tender = client.post(
            "/ui/api/tenders",
            data={"tender_id": "T-901", "title": "Validation Tender"},
            files={"file": ("tender.txt", b"# Tender T-901\n\n## R1\n\nA certificate is required.\n", "text/plain")},
        )
        assert tender.status_code == 200
        bad = client.post(
            "/ui/api/tenders",
            data={"tender_id": "T-902", "title": "Bad"},
            files={"file": ("tender.exe", b"not a document", "application/octet-stream")},
        )
        assert bad.status_code == 400

        first = client.post(
            "/ui/api/suppliers",
            data={"tender_id": "T-901", "name": "First Supplier"},
            files=[("files", ("same.txt", b"A tax compliance certificate is attached.\n", "text/plain"))],
        )
        assert first.status_code == 200
        second = client.post(
            "/ui/api/suppliers",
            data={"tender_id": "T-901", "name": "Second Supplier"},
            files=[("files", ("same.txt", b"A tax compliance certificate is attached.\n", "text/plain"))],
        )
        assert second.status_code == 400
        state = client.get("/ui/api/state?tender_id=T-901").json()
        assert len(state["suppliers"]) == 1
