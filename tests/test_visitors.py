import pytest
import time

from fastapi.testclient import TestClient

from backend.app import app
from multiturnlens_core import workspaces

ORIGIN = "https://multiturnlens.share.zrok.io"


def test_visitors_keep_separate_projects_runs_and_model_access(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITURNLENS_PUBLIC_ORIGIN", ORIGIN)
    monkeypatch.setenv("MULTITURNLENS_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unused-test-value")
    monkeypatch.setenv("MULTITURNLENS_TOTAL_CNY", "unlimited")
    headers = {"Origin": ORIGIN}
    with TestClient(app, base_url=ORIGIN, headers=headers) as first:
        second = TestClient(app, base_url=ORIGIN, headers=headers)
        assert first.get("/api/projects").status_code == 401
        for visitor in (first, second):
            visitor.get("/")
            assert visitor.cookies.get(workspaces.COOKIE)
            assert visitor.get("/api/config").json()["key_configured"] is False
            assert visitor.get("/api/config").json()["total_cap"] == 0
        assert first.cookies.get(workspaces.COOKIE) != second.cookies.get(workspaces.COOKIE)
        first.post("/api/visitor/model", json={"key": "synthetic-visitor-key", "limit": 1}).raise_for_status()
        invalid_key = "fake-public-test-key" * 300
        rejected = first.post("/api/visitor/model", json={"key": invalid_key, "limit": 1})
        assert rejected.status_code == 422 and invalid_key not in rejected.text
        from backend import visitor as visitor_api
        with monkeypatch.context() as small:
            small.setattr(visitor_api, "MAX_BODY", 64)
            for data in (b"a" * 100, iter([b"a" * 40, b"b" * 40])):
                assert first.post("/api/projects", content=data).status_code == 413
        assert first.get("/api/config").json()["total_cap"] == 1
        assert not second.get("/api/config").json()["key_configured"]
        p = first.post("/api/projects", json={"name": "第一位访客的项目"}).json()["id"]
        assert p not in [v["id"] for v in second.get("/api/projects").json()]
        assert first.post("/api/projects", json={"name": "wrong origin"}, headers={"Origin": "https://example.org"}).status_code == 403
        for payload in ({"name": "private", "endpoint": "http://127.0.0.1/chat"},
                        {"name": "local", "connector": "aichat", "model": "demo", "endpoint": "https://example.org"}):
            assert first.post("/api/products", json=payload).status_code >= 400
        assert first.post("/api/probe/local").status_code >= 400
        body = {"project": "travel", "scenarios": ["revision-01"], "settings": {"mode": "mock"}}
        runs = []
        for visitor in (first, second):
            res = visitor.post("/api/runs", json=body)
            res.raise_for_status()
            runs.append(res.json()["id"])
        for visitor, run, other in ((first, runs[0], runs[1]), (second, runs[1], runs[0])):
            assert visitor.get("/api/report/" + other).status_code == 404
            for _ in range(120):
                data = visitor.get("/api/runs/" + run).json()
                if data["status"] == "done":
                    break
                time.sleep(0.04)
            assert len(data["traces"][0]["turns"]) == 5
            assert data["status"] == "done"
            assert [r["id"] for r in visitor.get("/api/runs").json()] == [run]
        cookie = first.cookies.get(workspaces.COOKIE)
        second.close()
    with TestClient(app, base_url=ORIGIN, headers=headers) as reopened:
        reopened.cookies.set(workspaces.COOKIE, cookie)
        assert reopened.get("/api/report/" + runs[0]).status_code == 200
        assert reopened.get("/api/report/" + runs[1]).status_code == 404
        assert reopened.get("/api/config").json()["key_configured"]


def test_public_transport_keeps_tls_and_host(monkeypatch):
    import httpx
    import socket
    from adapters.public_http import PublicTransport

    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(2, 1, 6, "", ("8.8.8.8", 443))])
    def inspect(transport, request):
        assert request.url.host == "8.8.8.8"
        assert request.extensions["sni_hostname"] == "example.org"
        assert request.headers["host"] == "example.org"
        return httpx.Response(200)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", inspect)
    with httpx.Client(transport=PublicTransport()) as client:
        client.get("https://example.org/").raise_for_status()


def test_general_example_is_runnable_and_stays_out_of_customer_projects(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITURNLENS_PUBLIC_ORIGIN", ORIGIN)
    monkeypatch.setenv("MULTITURNLENS_DATA_DIR", str(tmp_path))
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        client.get("/")
        assert "example" in {p["id"] for p in client.get("/api/projects").json()}
        product, = client.get("/api/products?project=example").json()
        assert product["id"] == "general-example"
        cases = client.get("/api/scenarios?project=example").json()
        assert {s["topic"] for s in cases} == {"会议协作", "物流配送", "教育学习"}
        customer = client.post("/api/projects", json={"name": "新项目"}).json()["id"]
        assert client.get("/api/products?project=" + customer).json() == []
        assert client.get("/api/scenarios?project=" + customer).json() == []
        body = {"project": "example", "scenarios": [s["id"] for s in cases],
                "settings": {"mode": "example", "product_id": product["id"]}}
        assert client.post("/api/estimate", json=body).json()["calls"] == 0
        result = client.post("/api/runs", json=body)
        result.raise_for_status()
        for _ in range(120):
            record = client.get("/api/runs/" + result.json()["id"]).json()
            if record["status"] == "done":
                break
            time.sleep(.04)
        assert record["status"] == "done"
        assert record["config"]["models"] == {}
        for trace in record["traces"]:
            assert len(trace["turns"]) == 3
            assert all(turn["rule"]["verdict"] == "pass" for turn in trace["turns"])
        folder, = (tmp_path / "visitors").iterdir()
        (folder / "ready-with-example").unlink()
        assert client.get("/api/runs?project=example").json()[0]["id"] == result.json()["id"]
        assert len(client.get("/api/scenarios?project=example").json()) == 3


def test_compatible_evaluation_service_keeps_product_credentials_separate(tmp_path, monkeypatch):
    import json
    import httpx
    from adapters import model

    monkeypatch.setenv("MULTITURNLENS_DB", str(tmp_path / "eval.sqlite"))
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-product-key")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setenv("MULTITURNLENS_TOTAL_CNY", "0")
    with TestClient(app) as client:
        endpoint = "https://models.example.test/v1"
        profile = {"base": endpoint + "/chat/completions", "model": "second-model",
                   "key": "synthetic-eval-key", "limit": 1, "input_rate": 1, "output_rate": 2}
        client.post("/api/evaluation-model", json=profile).raise_for_status()
        saved = client.get("/api/config")
        assert "synthetic-" not in saved.text
        assert saved.json()["profiles"]["api"]["judge"] == "second-model"
        assert model.api_key("agent") == "synthetic-product-key"
        assert model.cap("agent") == 0
        assert model.cap("judge") == 1
        calls = []
        def respond(request):
            assert str(request.url) == endpoint + "/chat/completions"
            assert request.headers["Authorization"] == "Bearer synthetic-eval-key"
            body = json.loads(request.content)
            assert body["model"] == "second-model" and "thinking" not in body
            calls.append(body)
            return httpx.Response(200, json={"choices":[{"message":{"content":"好"}}],
                "usage":{"prompt_tokens":10,"completion_tokens":1}})
        original = httpx.Client
        with monkeypatch.context() as transport:
            transport.setattr(model.httpx, "Client", lambda **opts: original(transport=httpx.MockTransport(respond), **opts))
            for role in ("judge", "simulator"):
                assert model.call(role, [{"role":"user","content":"请核对"}],
                                  {"budget":1,"max_output":40}, "check", "api") == "好"
        assert len(calls) == 2
        assert client.post("/api/evaluation-model", json={**profile,"input_rate":None}).status_code == 422
        client.post("/api/evaluation-model", json={"key":"","limit":0}).raise_for_status()
        assert not client.get("/api/config").json()["evaluation_model"]


def test_supplier_billing_without_prices_preserves_receipts(tmp_path, monkeypatch):
    import httpx
    from adapters import model
    from backend.app import accounting, estimate_roles

    monkeypatch.setenv("MULTITURNLENS_DB", str(tmp_path / "billing.sqlite"))
    base = "https://api.openai.com/v1"
    with TestClient(app) as client:
        client.post("/api/evaluation-model", json={
            "base": base, "model": "fixture", "key": "test-key"
        }).raise_for_status()
        assert model.cap("judge") is None
        settings = {"budget": 0, "max_output": 100, "models": {}, "retries": 0}
        assert estimate_roles([("judge", "api")], settings, 1)["estimated_cny"] is None

        def respond(request):
            import json
            body = json.loads(request.content)
            assert body["max_completion_tokens"] == 100 and "temperature" not in body
            return httpx.Response(200, json={"choices": [{"message": {"content": "好"}}],
                "usage": {"total_tokens": 7, "prompt_tokens": 6, "completion_tokens": 1}})

        original = httpx.Client
        monkeypatch.setattr(model.httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(respond), **kw))
        assert model.call("judge", [], settings, "receipt", "api") == "好"
        assert accounting("receipt") == {"cost": None, "tokens": 7, "calls": 1, "reserved": 0}
        with pytest.raises(model.BudgetStop):
            model.call("judge", [], {**settings, "budget": 1}, "receipt", "api")
