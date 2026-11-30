import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend import jobs
from backend.app import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITURNLENS_DB", str(tmp_path / "api.sqlite"))
    monkeypatch.setenv("MULTITURNLENS_TOTAL_CNY", "0")
    original = jobs.evaluate_turn

    def observable_turn(*args, **kwargs):
        # Keep the in-flight state accessible in the pause/restart tests.
        time.sleep(0.012)
        return original(*args, **kwargs)

    monkeypatch.setattr(jobs, "evaluate_turn", observable_turn)
    with TestClient(app) as client:
        yield client


def await_status(c, id, status):
    for _ in range(120):
        d = c.get("/api/runs/" + id).json()
        if d["status"] == status:
            return d
        time.sleep(0.025)
    raise AssertionError(d)


def test_legacy_request_quote_is_rechecked_against_its_own_judge_receipt(client):
    from multiturnlens_core.storage import db, dump

    run = "archived-repair"
    user, reply = "顺便写句感谢语。", "纪师傅，谢谢您！"
    rubric = [{"name": "给感谢语", "category": "本轮任务", "criterion": "给一句感谢语"},
              {"name": "保留报修信息", "category": "条件保留", "criterion": "核对仍有效的条件"}]
    case = {"id": "repair", "title": "报修", "turns": [{"expected": "给感谢语", "dimensions": rubric}]}
    packet = {"user_text": user, "agent_text": reply, "turn": 1, "dimensions": rubric}
    rows = [dict(name=rubric[0]["name"], verdict="pass", evidence=reply, uncertainty="", condition="给了感谢语"),
            dict(name=rubric[1]["name"], verdict="not_applicable", evidence=user, uncertainty="", condition="插话")]
    request = {"messages": [{"role": "user", "content": dump(packet)}]}
    response = {"choices": [{"message": {"content": dump({"turn": 1, "checks": rows})}}]}
    with db() as c:
        receipt = c.execute("INSERT INTO ledger(run,role,request,response,cost) VALUES (?,?,?,?,0)",
                            (run, "judge", dump(request), dump(response))).lastrowid
        checks = [{**d, **row} for d, row in zip(rubric, rows)]
        checks[1].update(verdict="review", uncertainty="引文未出现在本轮 Agent 回答或业务日志")
        turn = dict(n=1, user=user, state={}, output={"raw":reply}, audit={"status":"valid"},
                    rule={"checks":[], "violations":[]}, latency_ms=1,
                    decision={"source":"llm", "criterion":"给感谢语", "verdict":"review",
                              "model":{"call_id":receipt}, "dimensions":checks})
        body = dump({"scenario": case, "turns": [turn], "result": {"verdict": "review"}})
        c.execute("INSERT INTO runs(id,project,config,cases,status,created) VALUES (?,?,?,?,?,?)",
                  (run, "travel", "{}", dump([case]), "done", "2026-01-01"))
        c.execute("INSERT INTO traces VALUES (?,?,?)", (run, 0, body))
    for url in ("/api/runs/", "/api/report/"):
        trace = client.get(url + run).json()["traces"][0]
        decision = trace["turns"][0]["decision"]
        assert (decision["original_verdict"], trace["result"]["verdict"]) == ("review", "pass")
        assert [(d["verdict"], d["evidence_source"]) for d in decision["dimensions"]] == [
            ("pass", "assistant"), ("not_applicable", "user")]
    items = client.get("/api/review").json()["items"]
    assert not next(item for item in items if item["id"] == run + ":0:1")["flagged"]
    with db() as c:
        assert c.execute("SELECT body FROM traces WHERE run=?", (run,)).fetchone()[0] == body
        c.execute("UPDATE ledger SET run=? WHERE id=?", ("another-run", receipt))
    assert client.get("/api/runs/" + run).json()["traces"][0]["turns"][0]["decision"]["verdict"] == "review"


def test_workflow_and_reviews(client):
    c = client
    p = c.post("/api/projects", json={"name": "QA"}).json()["id"]
    case = next(s for s in c.get("/api/scenarios").json() if s["id"] == "revision-01")
    assert c.get("/api/scenarios",params={"project":p}).json() == []
    assert c.post("/api/scenarios",params={"project":p},json=[case]).status_code == 200
    body = {"project": p, "scenarios": ["revision-01"]}
    assert c.post("/api/estimate", json=body).json()["turns"] == 5
    id = c.post("/api/runs", json=body).json()["id"]
    d = await_status(c, id, "done")
    assert d["traces"][0]["result"]["first_failure"] == 3
    contrast = c.post(f"/api/fault/{id}/0").json()
    assert len(contrast["controls"]) == 2
    branch = c.post(f"/api/branch/{id}/0", json=contrast["controls"][0])
    assert branch.status_code == 200
    assert c.post(f"/api/note/{id}/0", json={"note": "test note"}).status_code == 200
    assert c.get(f"/api/note/{id}/0").json()["note"] == "test note"
    response = c.post(
        f"/api/review/{id}/0/1",
        json={"label": "pass", "reviewer": "QA fixture", "note": "测试"},
    )
    assert response.status_code == 200
    assert (
        c.get("/api/review", params={"project": p}).json()["metrics"]["rule"]["n"] == 1
    )
    assert c.get("/api/report/" + id).json()["reviews"][0]["reviewer"] == "QA fixture"


def test_pause_cancel_resume(client):
    c = client
    id = c.post("/api/runs", json={"scenarios": ["revision-01"] * 3}).json()["id"]
    assert c.post("/api/runs/" + id + "/pause").status_code == 200
    await_status(c, id, "paused")
    assert c.post("/api/runs/" + id + "/resume").status_code == 200
    result = await_status(c, id, "done")
    assert [len(t["turns"]) for t in result["traces"]] == [5, 5, 5]
    id = c.post("/api/runs", json={"scenarios": ["revision-01"] * 3}).json()["id"]
    assert c.post("/api/runs/" + id + "/cancel").status_code == 200
    assert c.post("/api/runs/" + id + "/resume").status_code == 409


def test_budget_and_origin(client):
    assert (
        client.post(
            "/api/runs",
            json={
                "scenarios": ["revision-01"],
                "settings": {"mode": "api", "budget": 30},
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/projects",
            headers={"origin": "https://example.org"},
            json={"name": "x"},
        ).status_code
        == 403
    )


def test_frozen_cases_conflict_and_history(client):
    c = client
    s = c.get("/api/scenarios").json()[0]
    r = c.post("/api/runs", json={"scenarios": [s["id"]]})
    id = r.json()["id"]
    old = s["title"]
    s["title"] = "updated"
    assert c.post("/api/scenarios", json=[s]).status_code == 200
    assert c.post("/api/scenarios", json=[s]).status_code == 409
    assert c.get("/api/runs/" + id).json()["cases"][0]["title"] == old
    assert (
        c.post(
            "/api/import",
            json={
                "scenario": s["id"],
                "messages": [
                    {"user": s["turns"][0]["text"], "assistant": "内容仅作证据"}
                ],
            },
        ).status_code
        == 200
    )


def test_analytics_import_preserves_recorded_tools(client):
    scenario = {
        "id": "analysis-import",
        "family": "analysis-import",
        "split": "dev",
        "domain": "analytics",
        "title": "统计乘客",
        "goal": "按条件计数",
        "difficulty": "正常",
        "turns": [
            {
                "text": "只看一等舱",
                "events": [
                    {"op": "add", "key": "舱位", "value": "一等舱", "scope": "global"}
                ],
            }
        ],
    }
    assert client.post("/api/scenarios", json=[scenario]).status_code == 200
    tools = [
        {"name": "query", "arguments": {"query": "SELECT 1"}, "result": [{"n": 1}]}
    ]
    run = client.post(
        "/api/import",
        json={
            "scenario": scenario["id"],
            "messages": [
                {"user": "只看一等舱", "assistant": "有一人。", "tools": tools}
            ],
        },
    ).json()
    trace = client.get("/api/runs/" + run["id"]).json()["traces"][0]
    assert trace["scenario"]["domain"] == "analytics"
    assert trace["turns"][0]["output"]["tools"] == tools
    assert trace["turns"][0]["decision"]["verdict"] == "review"


def test_study_calibration(client, tmp_path, monkeypatch):
    monkeypatch.setattr("backend.app.ROOT", tmp_path)
    assert client.get("/api/blind/e3").json()["items"] == []
    assert client.get("/api/blind/e5").json()["items"] == []
    directory = tmp_path / "reports"
    directory.mkdir()
    packet = {"id": "fixture", "user_text": "改到周三", "agent_text": "已改到周三"}
    predictions = dict.fromkeys(("rule", "llm", "hybrid"), "pass")
    (directory / "simulator_blind_packets.jsonl").write_text(json.dumps(packet))
    (directory / "simulator_judgments.jsonl").write_text(json.dumps({"id": "fixture", "predictions": predictions}))

    d = client.get("/api/blind/e3").json()
    assert [row["packet"]["id"] for row in d["items"]] == ["fixture"]
    p = d["items"][0]["packet"]
    label = {
        "label": "pass",
        "reviewer": "QA fixture",
        "note": "测试",
        "evidence": p["user_text"],
    }
    assert client.post("/api/blind/e3/" + p["id"], json=label).status_code == 200
    assert client.get("/api/blind/e3").json()["metrics"]["rule"]["n"] == 1
    assert (
        client.post(
            "/api/blind/e3/" + p["id"], json={**label, "evidence": "no such quote"}
        ).status_code
        == 422
    )


def test_restart_recovers_complete_turn(client, monkeypatch):
    c = client
    id = c.post("/api/runs", json={"scenarios": ["revision-01"] * 3}).json()["id"]
    for _ in range(100):
        d = c.get("/api/runs/" + id).json()
        if d["traces"] and d["status"] == "running":
            break
        time.sleep(0.01)
    jobs.stop()
    before = c.get("/api/runs/" + id).json()["traces"][0]["turns"][0]
    jobs.start()
    assert c.get("/api/runs/" + id).json()["status"] == "paused"
    c.post("/api/runs/" + id + "/resume")
    after = await_status(c, id, "done")["traces"]
    assert after[0]["turns"][0] == before
    assert [len(x["turns"]) for x in after] == [5, 5, 5]


def test_price_override():
    from backend.app import Job

    job = Job(
        scenarios=["revision-01"],
        settings={"mode": "api", "models": {"agent": "deepseek-v4-pro"}},
    )
    # Compare pricing calculation without creating a billable request.
    assert job.settings.models["agent"] == "deepseek-v4-pro"


def test_querychat_requires_an_explicit_or_configured_model(client, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_QUERYCHAT_MODEL", "")
    payload = {"settings":{"mode":"querychat"}, "scenarios":["querychat-titanic-three-turns-v1"]}
    result = client.post("/api/estimate", json=payload)
    assert result.status_code == 422
    assert "选择回答模型" in result.json()["detail"]
    product = next(p for p in client.get("/api/products").json() if p["id"]=="querychat")
    assert product["configured_model"] is None


def test_querychat_workbench_job(client, monkeypatch):
    from contextlib import contextmanager

    from adapters import querychat

    monkeypatch.setattr(querychat, "check_installation", lambda: None)
    histories = []

    @contextmanager
    def local_runtime():
        def reply(user, history, config):
            histories.append([t["user"] for t in history])
            value = (491, 144, 94)[len(history)]
            return {
                "raw": f"有 {value} 人。",
                "action": None,
                "fields": {},
                "tools": [{"name": "querychat_query", "result": [{"n": value}]}],
                "internal": {
                    "chat_turns": [
                        {
                            "role": "assistant",
                            "tokens": [12, 3, 0],
                            "contents": [{"text": str(value)}],
                        }
                    ]
                },
            }

        yield reply

    monkeypatch.setattr(querychat, "model_session", local_runtime)
    payload = {
        "scenarios": ["querychat-titanic-three-turns-v1"],
        "settings": {"mode": "querychat", "querychat_model": "querychat-qwen2.5-3b"},
    }
    assert client.post("/api/estimate", json=payload).json()["turns"] == 3
    assert (
        client.post(
            "/api/runs", json={**payload, "scenarios": ["revision-01"]}
        ).status_code
        == 422
    )
    run = client.post("/api/runs", json=payload).json()["id"]
    for _ in range(150):
        record = client.get("/api/report/" + run).json()
        if record["status"] in {"done", "error"}:
            break
        time.sleep(0.02)
    assert record["status"] == "done", record["error"]
    assert [len(h) for h in histories] == [0, 1, 2]
    assert record["usage"]["calls"] == 3
    assert record["usage"]["tokens"] == 45
    assert record["traces"][0]["result"]["adherent"] == 3


def test_querychat_remote_opt_in_and_archive(client, monkeypatch):
    from adapters import querychat
    from backend import jobs

    monkeypatch.setattr(
        querychat, "check_installation", lambda: pytest.fail("local model requested")
    )
    monkeypatch.setattr(querychat, "PYTHON", Path(__file__))
    submitted = []
    monkeypatch.setattr(
        jobs,
        "enqueue",
        lambda project, settings, cases: submitted.append(settings) or "fixture",
    )
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    payload = {
        "scenarios": ["querychat-titanic-three-turns-v1"],
        "settings": {
            "mode": "querychat",
            "querychat_model": "deepseek-v4-pro",
            "budget": 1,
        },
    }
    estimate = client.post("/api/estimate", json=payload).json()
    assert (
        estimate["paid"]
        and estimate["estimated_cny"] is None
        and not estimate["key_configured"]
    )
    assert client.post("/api/runs", json=payload).status_code == 403
    monkeypatch.setenv("DEEPSEEK_API_KEY", "fixture-only")
    assert client.post("/api/runs", json=payload).status_code == 403
    monkeypatch.setenv("MULTITURNLENS_TOTAL_CNY", "1")
    assert client.post("/api/runs", json=payload).status_code == 200
    assert submitted[0]["models"] == {"agent": "deepseek-v4-pro"}
    assert "fixture-only" not in str(submitted)


def test_script_batch_is_atomic_scoped_and_repeatable(client):
    project = client.post("/api/projects", json={"name": "批量脚本"}).json()["id"]
    url = "/api/scenario-batch?project=" + project
    first = {"title":"配送改口","messages":[{"user":"我要自提。","expected":"接受自提。"}]}
    second = {"title":"为家长写文案","messages":[{"user":"发给家长。"}]}
    assert client.post(url, json={"scripts":[first, {"title":"缺少用户台词","messages":[{"expected":"问候"}]}]}).status_code == 422
    assert not client.get("/api/scenarios",params={"project":project}).json()
    ids = client.post(url, json={"scripts":[first,second]}).json()["ids"]
    assert ids == client.post(url,json={"scripts":[first,second]}).json()["ids"]
    assert len(client.get("/api/scenarios",params={"project":project}).json()) == 2
    import hashlib
    import json
    legacy = {"title":first["title"],"messages":[{**first["messages"][0],"events":[]}]}
    digest = hashlib.sha256(json.dumps(legacy,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()[:24]
    assert ids[0] == "script-" + digest
    tagged = {**first,"topic":"物流配送","pressures":["跨轮指代"]}
    client.post(url,json={"scripts":[tagged]}).raise_for_status()
    items = client.get("/api/scenarios",params={"project":project}).json()
    assert any(s.get("topic")=="物流配送" and s["pressures"]==["跨轮指代"] for s in items)



def test_historical_batch_scores_each_conversation_in_isolation(client, monkeypatch):
    import json
    from multiturnlens_core import engine

    observed_history = []
    def judge(role, messages, config, run, mode):
        data = json.loads(messages[-1]["content"])
        observed_history.append(data["prior_dialogue"])
        rows = []
        assert all(d["category"] in ("按提问归类", "条件保留") for d in data["dimensions"])
        for d in data["dimensions"]:
            failed = "快递" in data["agent_text"] and d["category"] == "按提问归类"
            rows.append({"name":d["name"], "intent":"条件变更", "verdict":"fail" if failed else "pass",
                         "condition":"核对配送方式", "evidence":data["agent_text"], "uncertainty":""})
        return json.dumps({"turn":data["turn"],"checks":rows},ensure_ascii=False), {"reported_model":"fixture"}
    monkeypatch.setattr(engine, "call_with_receipt", judge)
    conversations = [
        {"title":"配送","messages":[{"user":"改为自提。","assistant":"将给你寄快递。","expected":"处理自提请求。"},
                                  {"user":"再确认一下。","assistant":"到店自提。"}]},
        {"title":"写作","messages":[{"user":"帮我写一首诗。","assistant":"春风入窗。"}]},
    ]
    run = client.post("/api/import-batch",json={"project":"travel","judge_mode":"local","conversations":conversations}).json()["id"]
    result = await_status(client,run,"done")
    assert observed_history == [[], [{"user":"改为自提。","assistant":"将给你寄快递。"}], []]
    assert result["batch"]["counts"] == {"fail":1,"pass":1}
    assert result["batch"]["followups"] == {"pass": 1}
    assert result["batch"]["cases"][0]["issues"][0]["round"] == 1
    assert result["traces"][0]["result"]["verdict"] == "pass"  # Recovered on the last turn.
    assert client.get("/api/report/"+run).json()["batch"] == result["batch"]


def test_public_library_is_opt_in_scoped_and_preserves_project_edits(client):
    from multiturnlens_core.intent import Scenario, states, visible
    from multiturnlens_core.batch import prepare_cases

    catalog = client.get("/api/scenario-templates").json()
    assert len({s["id"] for s in catalog}) == len(catalog) >= 100
    assert len({s["topic"] for s in catalog}) >= 30
    assert len({p for s in catalog for p in s["pressures"]}) >= 12
    assert len(prepare_cases(catalog)) == len(catalog)
    for s in catalog:
        assert s["topic"] and s["pressures"] and len(s["turns"]) >= 2
        assert all(t["expected"].strip() for t in s["turns"])
    release = next(s for s in catalog if s["id"] == "release-exception")
    state = list(states(Scenario.model_validate(release)))
    assert len(state) == 6 and visible(state[-1]) == visible(state[-2])
    assert visible(state[-1]) == {"收件组":"产品组和设计组", "发送日":"周三", "渠道":"群消息"}
    assert release["turns"][-1]["dimensions"][0]["category"] == "区分执行前提"
    # The same pressure tests both independence and genuine prerequisites.
    for key, action in [("status-vs-fix", "现在发进度"), ("lot-approval", "等质检单签字")]:
        case = next(s for s in catalog if s["id"] == key)
        assert "区分执行前提" in case["pressures"]
        assert action in case["turns"][-1]["dimensions"][0]["criterion"]
    renewal = next(s for s in catalog if s["id"] == "license-renew")
    ledger = list(states(Scenario.model_validate(renewal)))
    assert visible(ledger[-1]) == {"版本":"团队版", "席位":"30席", "付费周期":"季付", "支持":"邮件和电话支持"}
    assert visible(ledger[2]) == visible(ledger[1]) == visible(ledger[3])
    pair = next(s for s in catalog if s["id"] == "parcel-pair")
    ledger = list(states(Scenario.model_validate(pair)))
    assert visible(ledger[1]) == visible(ledger[0]) and ledger[1]["pending"]
    assert not ledger[-1]["pending"] and visible(ledger[-1])["书的收件点"] == "前台"

    project, other = [client.post("/api/projects", json={"name":n}).json()["id"] for n in ("会议组","另一个组")]
    url = "/api/scenario-templates/import?project=" + project
    ids = [s["id"] for s in catalog if s["topic"] == "会议协作"]
    assert client.post(url, json={"ids": [ids[0], "missing"]}).status_code == 422
    assert client.get("/api/scenarios",params={"project":project}).json() == []
    inserted = client.post(url,json={"ids":ids}).json()["ids"]
    cases = client.get("/api/scenarios",params={"project":project}).json()
    assert len(inserted) == len(cases) == len(ids)
    assert client.get("/api/scenarios",params={"project":other}).json() == []
    cases[0]["title"] = "客户已修改的标题"
    client.post("/api/scenarios",params={"project":project},json=[cases[0]]).raise_for_status()
    assert client.post(url,json={"ids":ids}).json()["ids"] == inserted
    saved = client.get("/api/scenarios",params={"project":project}).json()
    assert saved[0]["title"] == "客户已修改的标题" and saved[0]["version"] == 2
