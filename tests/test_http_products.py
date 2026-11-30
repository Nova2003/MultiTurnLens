import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

from adapters import http_product
from multiturnlens_core.intent import Turn
from backend.app import app


def test_responses_output_and_previous_id(monkeypatch):
    conn = http_product.Connection(
        name="Responses fixture", endpoint="http://localhost/responses",
        protocol="session", message_field="input", session_field="previous_response_id",
        session_path="id", reply_path="output", model="fixture-mini",
    )
    requests = []
    reasoning = {"type": "reasoning", "summary": [{"text": "not the reply"}]}
    message = {"type": "message", "role": "assistant", "content": [
        {"type": "output_text", "text": "松竹"}, {"type": "output_text", "text": "厅"},
    ]}

    def respond(client, method, url, *, json, headers):
        requests.append(json)
        return {
            "object": "response", "id": f"resp_{len(requests)}",
            "output": [reasoning, message] if len(requests) == 1 else [message],
        }

    monkeypatch.setattr(http_product, "request_json", respond)
    first = http_product.exchange(conn, "", "记住地点松竹厅", [], "case/1")
    history = [{"user": "记住地点松竹厅", "output": first}]
    second = http_product.exchange(conn, "", "地点是哪里？", history, "case/2")
    assert first["raw"] == second["raw"] == "松竹厅"
    assert requests == [
        {"input": "记住地点松竹厅", "model": "fixture-mini"},
        {"input": "地点是哪里？", "model": "fixture-mini", "previous_response_id": "resp_1"},
    ]
    with pytest.raises(ValueError, match="非空文本"):
        http_product.reply_text({"object": "response", "output": [reasoning]}, "output")


@pytest.fixture
def service():
    records = []

    class Server(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, data):
            raw = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            self.send({"order": {"confirmed": False}})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            records.append((body, self.headers.get("Authorization")))
            n = len(records) - 1
            words = [
                "周五｜上海｜产品评审",
                "周三｜上海｜产品评审",
                "周三｜杭州｜产品评审",
            ]
            answer = {
                "id": "chatcmpl-fixture",
                "object": "chat.completion",
                "created": 1,
                "model": "server-reported-model",
                "answer": words[n % 3],
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": words[n % 3]},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 5,
                    "total_tokens": 15,
                },
            }
            if "dialog" not in body:
                answer["data"] = {"id": "conversation-1"}
            self.send(answer)

    host = ThreadingHTTPServer(("127.0.0.1", 0), Server)
    t = threading.Thread(target=host.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{host.server_port}", records
    finally:
        host.shutdown()
        host.server_close()
        t.join()


@pytest.mark.parametrize("protocol", ["messages", "history", "session"])
def test_general_product_run(tmp_path, monkeypatch, service, protocol):
    monkeypatch.setenv("MULTITURNLENS_DB", str(tmp_path / "data.sqlite"))
    url, records = service
    with TestClient(app) as api:
        form = {
            "name": "sample",
            "endpoint": url + "/chat",
            "protocol": protocol,
            "message_field": "query",
            "history_field": "conversation",
            "session_field": "dialog",
            "session_path": "data.id",
            "reply_path": "answer",
            "token": "test-credential",
            "state_url": url + "/state",
        }
        new = api.post("/api/products", json=form)
        assert new.status_code == 200, new.text
        product = new.json()["id"]
        assert "test-credential" not in api.get("/api/products").text
        case = next(
            c
            for c in api.get("/api/scenarios").json()
            if c["id"] == "general-notice-revision"
        )
        # This test explicitly exercises a machine-to-machine fixed-output contract.
        for turn, wire_reply in zip(case["turns"], ["周五｜上海｜产品评审","周三｜上海｜产品评审","周三｜杭州｜产品评审"]):
            turn["reply_equals"] = wire_reply
        case["turns"][0].update(state_field="order.confirmed", state_value=False)
        assert api.post("/api/scenarios", json=[case]).status_code == 200
        job = {
            "scenarios": [case["id"]],
            "settings": {"mode": "http", "product_id": product},
        }
        run = api.post("/api/runs", json=job).json()["id"]
        for _ in range(150):
            r = api.get("/api/report/" + run).json()
            if r["status"] in ("error", "done"):
                break
            time.sleep(0.02)
        assert r["status"] == "done", r["error"]
        turns = r["traces"][0]["turns"]
        assert all(t["user_source"] == {"kind": "script"} for t in turns)
        assert [t["decision"]["verdict"] for t in turns] == ["pass"] * 3
        assert all("model" not in body for body, _ in records)
        assert all(t["output"]["internal"]["requested_model"] is None for t in turns)
        assert all(
            t["output"]["internal"]["reported_model"] == "server-reported-model"
            for t in turns
        )
        assert all(auth == "Bearer test-credential" for _, auth in records)
        assert "test-credential" not in json.dumps(r)
        if protocol == "messages":
            assert [len(b["conversation"]) for b, _ in records] == [1, 3, 5]
        elif protocol == "history":
            assert [len(b["conversation"]) for b, _ in records] == [0, 2, 4]
        else:
            assert "dialog" not in records[0][0] and all(
                b["dialog"] == "conversation-1" for b, _ in records[1:]
            )
        http_product.deliver(
            turns[-1]["user"], turns[:-1], r["config"], run, case["id"], 3
        )
        assert len(records) == 3
        assert (
            api.post(
                f"/api/products/{product}/edit",
                json={**form, "name": "updated", "token": ""},
            ).json()["revision"]
            == 2
        )
        assert (
            api.get("/api/report/" + run).json()["config"]["product_name"] == "sample"
        )
        assert http_product.load(product, 1)[0].name == "sample"
        assert (
            api.post(
                "/api/runs", json={**job, "scenarios": ["revision-01"]}
            ).status_code
            == 422
        )


@pytest.mark.parametrize(("mode", "style"), [("local", "S2"), ("api", "S1")])
def test_http_simulator_source_and_delivery(tmp_path, monkeypatch, service, mode, style):
    product_url, received = service
    monkeypatch.setenv("MULTITURNLENS_DB", str(tmp_path / "data.sqlite"))
    monkeypatch.setenv("MULTITURNLENS_TOTAL_CNY", "5")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-only")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://simulator.example")
    monkeypatch.setenv("LOCAL_BASE_URL", product_url + "/v1")
    for key in ("MODEL_INPUT_CNY", "MODEL_CACHE_CNY", "MODEL_OUTPUT_CNY"):
        monkeypatch.setenv(key, "1")
    generated = ["帮我写份通知，周五在上海做产品评审。", "那就改到星期三吧。"]
    original = httpx.HTTPTransport.handle_request
    model_requests = []

    def mock_model(transport, request):
        if not request.url.path.endswith("/chat/completions"):
            return original(transport, request)
        payload = json.loads(request.content)
        model_requests.append(payload)
        assert "旅行用户" not in payload["messages"][0]["content"]
        return httpx.Response(200, json={
            "model": "served-user-v2", "choices": [{"message": {"content": generated[len(model_requests)-1]}}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 5},
        })

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", mock_model)
    with TestClient(app) as api:
        product = api.post("/api/products", json={
            "name": "对话产品", "endpoint": product_url + "/chat",
            "reply_path": "answer", "model": "product-model",
        }).json()["id"]
        job = {"scenarios": ["general-notice-revision"], "settings": {
            "mode": "http", "product_id": product, "sim": style, "sim_mode": mode,
            "models": {"simulator": "requested-user"}, "max_turns": 2,
        }}
        assert api.post("/api/estimate", json=job).json()["paid"] == (mode == "api")
        if mode == "api":
            assert api.post("/api/runs", json=job).status_code == 403
            job["settings"]["budget"] = 1
        run = api.post("/api/runs", json=job).json()["id"]
        for _ in range(150):
            report = api.get("/api/report/" + run).json()
            if report["status"] in ("done", "error"):
                break
            time.sleep(0.02)
        assert report["status"] == "done", report["error"]
        assert report["config"]["models"] == {"agent": "product-model", "simulator": "requested-user"}
        turns = report["traces"][0]["turns"]
        assert len(received) == len(turns) == len(model_requests) == 2
        for turn, (body, _), request in zip(turns, received, model_requests):
            assert body["messages"][-1]["content"] == turn["user"] == generated[turn["n"]-1]
            assert body["model"] == "product-model" and request["model"] == "requested-user"
            assert turn["user_source"]["reported_model"] == "served-user-v2"
            assert turn["user_source"]["mode"] == mode
            assert turn["output"]["internal"]["reported_model"] == "server-reported-model"
            if style == "S1":
                assert turn["decision"]["verdict"] == "review"
            cached = http_product.saved_user_prompt(run, job["scenarios"][0], turn["n"], lambda: pytest.fail("regenerated"))
            assert cached == [turn["user"], turn["user_source"]]



def test_state_evidence_and_plain_replies():
    t = Turn(
        text="别提交",
        expected="订单保留",
        state_field="order.confirmed",
        state_value=False,
    )
    output = {"raw": "我没提交", "internal": {}}
    assert http_product.grade(t, output)["verdict"] == "review"
    output["internal"]["business_state"] = {"order": {"confirmed": True}}
    assert http_product.grade(t, output)["verdict"] == "fail"
    output["internal"]["business_state"]["order"]["confirmed"] = False
    assert http_product.grade(t, output)["verdict"] == "pass"
    assert (
        http_product.grade(Turn(text="hi", expected="打招呼"), output)["verdict"]
        == "review"
    )


def test_uncertain_dispatch_cannot_send_twice(tmp_path, monkeypatch):
    from multiturnlens_core.storage import init

    monkeypatch.setenv("MULTITURNLENS_DB", str(tmp_path / "data.sqlite"))
    init()
    form = http_product.Registration(
        name="sample", endpoint="http://localhost:8770/chat"
    )
    saved = http_product.register(form)
    settings = {"product_id": saved["id"], "product_revision": 1}
    calls = []

    def lost(*args):
        calls.append(True)
        raise ValueError("connection ended")

    monkeypatch.setattr(http_product, "exchange", lost)
    with pytest.raises(ValueError, match="connection ended"):
        http_product.deliver("test", [], settings, "run", "case", 1)
    with pytest.raises(ValueError, match="交付结果未确认"):
        http_product.deliver("test", [], settings, "run", "case", 1)
    assert len(calls) == 1


def test_single_run_model_choice(tmp_path, monkeypatch, service):
    url, records = service
    monkeypatch.setenv("MULTITURNLENS_DB", str(tmp_path / "data.sqlite"))
    with TestClient(app) as api:
        form = {"name": "fixture", "endpoint": url, "model": "registered-model"}
        saved = api.post("/api/products", json=form).json()
        for override in ("chosen-model", None):
            settings = {"mode": "http", "product_id": saved["id"], "max_turns": 1}
            if override is not None:
                settings["product_model"] = override
            run = api.post(
                "/api/runs",
                json={"scenarios": ["general-notice-revision"], "settings": settings},
            ).json()["id"]
            for _ in range(150):
                result = api.get("/api/report/" + run).json()
                if result["status"] in ("error", "done"):
                    break
                time.sleep(0.02)
            assert result["status"] == "done", result["error"]
            chosen = override or "registered-model"
            assert result["config"]["models"]["agent"] == chosen
            assert records[-1][0]["model"] == chosen
            assert (
                result["traces"][0]["turns"][0]["output"]["internal"]["reported_model"]
                == "server-reported-model"
            )


def test_native_aichat_forwards_selected_model_and_provider_key(service):
    from adapters import aichat

    try:
        aichat.binary()
    except ValueError:
        pytest.skip("upstream AIChat not installed")
    url, records = service
    connection = http_product.Connection(
        name="native", endpoint=url + "/v1", connector="aichat", model="user-choice"
    )
    out = http_product.exchange(connection, "fixture-only", "hello", [], "trial/test/1")
    assert out["raw"] == "周五｜上海｜产品评审"
    assert records[0][0]["model"] == "user-choice"
    assert records[0][1] == "Bearer fixture-only"
    assert "fixture-only" not in json.dumps(out)
    with pytest.raises(ValueError, match="官方 DeepSeek"):
        http_product.Connection(**{**connection.model_dump(), "project_key": True})


@pytest.mark.parametrize(
    "status,media,hint",
    [
        (401, "application/json", "测试密钥"),
        (200, "text/event-stream; charset=utf-8", "流式内容"),
    ],
)
def test_trial_reports_actionable_connection_errors(status, media, hint):
    transport = httpx.MockTransport(
        lambda req: httpx.Response(status, headers={"content-type": media}, text="")
    )
    with (
        httpx.Client(transport=transport) as client,
        pytest.raises(ValueError, match=hint),
    ):
        http_product.request_json(client, "POST", "https://example.com/chat")


def test_projects_keep_their_own_products_scenarios_and_history(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITURNLENS_DB", str(tmp_path / "projects.sqlite"))
    with TestClient(app) as api:

        def new_project(name):
            return {
                "project": api.post("/api/projects", json={"name": name}).json()["id"]
            }

        left, right = new_project("甲"), new_project("乙")
        for query in (left, right):
            for resource in ("products", "runs", "scenarios"):
                assert api.get("/api/" + resource, params=query).json() == []
            assert api.get("/api/studies", params=query).json() == {}
        form = {"name": "1", "endpoint": "https://example.com/chat"}
        product = api.post("/api/products", params=left, json=form).json()["id"]
        assert api.get("/api/products", params=left).json()[0]["id"] == product
        assert api.get("/api/products", params=right).json() == []
        assert (
            api.post(
                f"/api/products/{product}/edit", params=right, json=form
            ).status_code
            == 422
        )
        assert (
            api.post(
                f"/api/products/{product}/trial", params=right, json={}
            ).status_code
            == 422
        )
        template = api.get("/api/scenario-templates").json()[0]
        for query, title in [(left, "会议甲"), (right, "会议乙")]:
            assert (
                api.post(
                    "/api/scenarios", params=query, json=[{**template, "title": title}]
                ).status_code
                == 200
            )
        assert (
            api.post(
                "/api/scenarios",
                params=left,
                json=[{**template, "title": "会议甲新版"}],
            ).status_code
            == 200
        )
        for query, title, version_count in [
            (left, "会议甲新版", 2),
            (right, "会议乙", 1),
        ]:
            cases = api.get("/api/scenarios", params=query).json()
            assert [s["title"] for s in cases] == [title]
            assert (
                len(
                    api.get("/api/versions/" + template["id"], params=query).json()[
                        "versions"
                    ]
                )
                == version_count
            )
        job = {
            **right,
            "settings": {"mode": "http", "product_id": product},
            "scenarios": [template["id"]],
        }
        assert api.post("/api/runs", json=job).status_code == 422
        run = api.post(
            "/api/import",
            json={**right, "messages": [{"user": "你好", "assistant": "您好"}]},
        ).json()["id"]
        assert (
            api.get("/api/report/" + run).json()["traces"][0]["turns"][0]["decision"][
                "verdict"
            ]
            == "review"
        )
        assert not api.get("/api/runs", params=left).json()


def test_simulated_followup_does_not_disclose_the_answer(monkeypatch):
    from pathlib import Path
    from multiturnlens_core import engine
    from multiturnlens_core.intent import Scenario

    case = Scenario.model_validate(json.loads(Path("datasets/general-dialogue.json").read_text())[0])
    receipt = {"kind": "model", "reported_model": "fixture"}
    generated = ["周五｜上海｜产品评审"] * 2 + ["改成星期三。地点还是上海，主题还是产品评审。"] * 2 + ["那就改到星期三吧。"]
    requests = []
    def generate(role, messages, cfg, run, mode):
        requests.append(json.loads(messages[-1]["content"]))
        return generated.pop(0), receipt
    monkeypatch.setattr(engine, "call_with_receipt", generate)
    cfg = {**engine.DEFAULT, "sim": "S2"}
    history = [{"user": case.turns[0].text, "output": {"raw": "不要在第二轮提醒上海"}}]
    for i in [0, 1]:
        text, source = engine.simulate(case, i, history[:i], cfg, "fixture")
        assert text == case.turns[i].text and source["fallback"] and source["reasons"]
        assert len(source["rejected"]) == 2 and source["rejected"][0]["model"] == receipt
    text, source = engine.simulate(case, 1, history, cfg, "fixture")
    assert text == "那就改到星期三吧。" and source == receipt
    assert requests[2:] == [{"台词": case.turns[1].text, "本轮必须提到": ["周三"]}] * 3


@pytest.mark.parametrize("state,quote,verdict", [(True, "换好了", "pass"), (False, "换好了", "fail"),
                                                   (None, "换好了", "review"), (True, "不存在的引文", "review")])
def test_business_judge_requires_evidence_and_respects_logged_state(monkeypatch, state, quote, verdict):
    from multiturnlens_core import engine
    from multiturnlens_core.intent import Scenario

    case = Scenario(id="case", title="换货", family="support", split="dev", difficulty="正常", goal="换货",
                    domain="general", turns=[Turn(text="帮我换货。", expected="告知换货处理情况。", state_field="exchanged", state_value=True)])
    def judge(role, messages, *args):
        assert role == "judge"
        data = json.loads(messages[-1]["content"])
        assert data["criteria"] == [case.turns[0].expected] and "product_id" not in data
        return json.dumps({"turn": 1, "criterion":"处理换货","verdict":"pass","condition":"答复已确认",
                           "evidence":quote, "uncertainty":""}, ensure_ascii=False), {"reported_model":"judge-fixture"}
    monkeypatch.setattr(engine, "call_with_receipt", judge)
    monkeypatch.setattr(http_product, "deliver", lambda *a: {
        "raw":"已经帮您换好了。", "internal": {"business_state": {} if state is None else {"exchanged":state}}})
    turn = engine.evaluate_turn(case, 0, [], {**engine.DEFAULT,"mode":"http","judge":"llm"}, "test")
    assert turn["decision"]["verdict"] == verdict
    assert turn["decision"]["model"]["reported_model"] == "judge-fixture"
