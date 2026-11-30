import json
import hashlib
import os
import re
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit

import httpx
from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from adapters import http_product
from adapters.model import api_key, cap, config, json_object, prices, setting
from multiturnlens_core.audit import calibration_metrics, grade_dimensions, validate_semantic
from multiturnlens_core.engine import DEFAULT, aggregate, evaluate_turn, outcome, run_sync
from multiturnlens_core.fault import controls, failure, materialize, minimize
from multiturnlens_core.intent import Event, JudgmentDimension, Pressure, Scenario, Topic, states
from multiturnlens_core.storage import ROOT, db, dump
from multiturnlens_core.batch import prepare_cases, batch_summary
from multiturnlens_core.regression import compare, identity
from backend import jobs, visitor
from multiturnlens_core import workspaces

# Paid model settings are read on demand, including after the user saves a new key.
for name, value in ({} if workspaces.origin() else dotenv_values(ROOT / ".env")).items():
    if (
        value is not None
        and name not in {"MULTITURNLENS_TOTAL_CNY", "AGENTLENS_TOTAL_CNY"}
        and not name.startswith(("DEEPSEEK_", "MODEL_"))
    ):
        os.environ.setdefault(name, value)


@asynccontextmanager
async def lifespan(app):
    if workspaces.origin():
        visitor.validate_config()
    jobs.start()
    if not workspaces.origin():
        jobs.seed()
    yield
    jobs.stop()


app = FastAPI(title="MultiTurnLens", lifespan=lifespan)
app.add_middleware(visitor.PublicBodyLimit)


@app.middleware("http")
async def local_origin(request: Request, call_next):
    if workspaces.origin():
        return await visitor.dispatch(request, call_next)
    host = request.url.hostname
    if host not in ("localhost", "127.0.0.1", "::1", "testserver"):
        return JSONResponse({"detail": "仅允许本地工作区"}, 403)
    if (
        request.method not in ("GET", "HEAD")
        and request.headers.get("origin")
        and request.headers["origin"] != str(request.base_url).rstrip("/")
    ):
        return JSONResponse({"detail": "跨域写入被拒绝"}, 403)
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    if request.url.path.startswith("/api/products") or request.url.path in ("/api/visitor/model", "/api/evaluation-model"):
        return JSONResponse({"detail":"；".join(".".join(map(str,e["loc"][1:])) + " " + e["msg"] for e in exc.errors())}, 422)
    return await request_validation_exception_handler(request, exc)


@app.exception_handler(ValueError)
async def value_error(request, e):
    return JSONResponse({"detail": str(e)[:500]}, 422)


class Settings(BaseModel):
    agent: Literal["T0", "T1", "T2"] = "T0"
    mode: Literal["mock", "local", "api", "custom", "querychat", "http", "example"] = "mock"
    product_id: str = Field(default="", max_length=60)
    product_model: str | None = Field(default=None, min_length=1, max_length=160)
    querychat_model: Literal[
        "querychat-qwen2.5-3b", "deepseek-v4-pro", "deepseek-flash"
    ] | None = Field(
        default_factory=lambda: setting("DEEPSEEK_QUERYCHAT_MODEL") or None,
        validate_default=True,
    )
    sim: Literal["S0", "S1", "S2"] = "S0"
    sim_mode: Literal["local", "api"] = "local"
    sim_protocol: Literal["session", "turn_prompt"] = "session"
    judge: Literal["rule", "llm", "hybrid"] = "rule"
    judge_mode: Literal["local", "api"] = "local"
    budget: float = Field(default=0, ge=0, le=10000, allow_inf_nan=False)
    max_turns: int = Field(default=24, ge=1, le=24)
    max_output: int = Field(default=180, ge=16, le=2048)
    retries: int = Field(default=0, ge=0, le=2)
    seed: int = 41
    models: dict[Literal["agent", "simulator", "judge"], str] = Field(
        default_factory=dict
    )

    @model_validator(mode="after")
    def semantic_output_budget(self):
        if self.mode == "http" and self.judge == "llm" and "max_output" not in self.model_fields_set:
            self.max_output = 1600
        return self

    @field_validator("models")
    @classmethod
    def validate_models(cls, value):
        if any(not re.fullmatch(r"[A-Za-z0-9._:/-]{1,120}", v) for v in value.values()):
            raise ValueError("模型名称格式无效")
        return value


class Job(BaseModel):
    project: str = "travel"
    scenarios: list[str] = Field(min_length=1, max_length=100)
    settings: Settings = Field(default_factory=Settings)


class Project(BaseModel):
    name: str = Field(min_length=1, max_length=60)


class Label(BaseModel):
    label: Literal["pass", "fail", "review"]
    reviewer: str = Field(min_length=1, max_length=60)
    note: str = Field(min_length=1, max_length=1600)


class BlindLabel(Label):
    defect_id: str = Field(default="", max_length=120)
    evidence: str = Field(min_length=1, max_length=1600)


class Msg(BaseModel):
    user: str = Field(min_length=1, max_length=5000)
    assistant: str = Field(min_length=1, max_length=15000)
    tools: list[dict] = Field(default_factory=list, max_length=64)


class Import(BaseModel):
    scenario: str | None = None
    project: str = "travel"
    messages: list[Msg] = Field(min_length=1, max_length=24)


class ScriptLine(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user: str = Field(min_length=1, max_length=5000)
    expected: str | None = Field(default=None, min_length=1, max_length=800)
    events: list[Event] = Field(default_factory=list, max_length=24)


class DialogueScript(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: Topic = ""
    pressures: list[Pressure] = Field(default_factory=list, max_length=16)
    title: str = Field(min_length=1, max_length=100)
    messages: list[ScriptLine] = Field(min_length=1, max_length=24)


class TemplateSelection(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=100)


class ScriptBatch(BaseModel):
    scripts: list[DialogueScript] = Field(min_length=1, max_length=100)


class TranscriptTurn(Msg):
    expected: str | None = Field(default=None, min_length=1, max_length=800)


class Transcript(BaseModel):
    title: str = Field(min_length=1, max_length=100)
    messages: list[TranscriptTurn] = Field(min_length=1, max_length=24)


class TranscriptBatch(BaseModel):
    project: str
    judge_mode: Literal["review", "local", "api"] = "review"
    budget: float = Field(default=0, ge=0, le=10000, allow_inf_nan=False)
    conversations: list[Transcript] = Field(min_length=1, max_length=100)


def require(row):
    if row is None:
        raise HTTPException(404, "记录不存在")
    return row


def get_run(run):
    with db() as c:
        return dict(
            require(c.execute("SELECT * FROM runs WHERE id=?", (run,)).fetchone())
        )


def get_cases(ids, project="travel"):
    with db() as c:
        return [
            json.loads(
                require(
                    c.execute("SELECT body FROM workspace_scenarios WHERE project=? AND id=?", (project,i)).fetchone()
                )[0]
            )
            for i in ids
        ]


def read_trace(connection, run, body):
    """Present corrected legacy citation checks without rewriting recorded runs or judge calls."""
    trace = json.loads(body)
    for turn in trace["turns"]:
        decision = turn["decision"]
        if decision.get("source") != "llm":
            continue
        old = decision.get("dimensions") or []
        candidates = {d["name"] for d in old if d.get("category") == "条件保留"
                      and d.get("uncertainty") == "引文未出现在本轮 Agent 回答或业务日志"
                      and d.get("verdict") == "review" and d.get("evidence") and d["evidence"] in turn["user"]}
        if not candidates:
            continue
        receipt = connection.execute(
            "SELECT request,response FROM ledger WHERE run=? AND role='judge' AND id=?",
            (run, (decision.get("model") or {}).get("call_id")),
        ).fetchone()
        if not receipt:
            continue
        n = turn["n"]
        try:
            packet = json.loads(json.loads(receipt["request"])["messages"][-1]["content"])
            response = json_object(json.loads(receipt["response"])["choices"][0]["message"]["content"])
            rubric = trace["scenario"]["turns"][n-1]["dimensions"]
            if (packet.get("user_text") != turn["user"] or packet.get("agent_text") != turn["output"]["raw"]
                    or packet.get("dimensions") != rubric or packet.get("turn") != n):
                continue
            dimensions = [JudgmentDimension.model_validate(d) for d in rubric]
            summary, checks = grade_dimensions(dimensions, response, n, packet)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            continue  # An incomplete historical receipt cannot justify a revised score.
        before = {d["name"]: d["verdict"] for d in old}
        after = {d["name"]: d["verdict"] for d in checks}
        corrected = {d["name"] for d in checks if d["verdict"] == "not_applicable" and d.get("evidence_source") == "user"
                     and d["name"] in candidates}
        if not corrected or after != {**before, **dict.fromkeys(corrected, "not_applicable")}:
            continue
        judge = validate_semantic(summary, n, packet)
        turn["decision"] = {**decision, **judge, "judge": judge, "dimensions": checks,
                            "criterion": decision["criterion"], "original_verdict": decision["verdict"]}
    if any(t["decision"].get("original_verdict") for t in trace["turns"]):
        trace["result"] = outcome(trace)
    return trace


def traces(run):
    with db() as c:
        return [
            read_trace(c, run, r[0])
            for r in c.execute(
                "SELECT body FROM traces WHERE run=? ORDER BY idx", (run,)
            )
        ]


def trace_at(run, idx):
    with db() as c:
        return read_trace(c, run,
            require(
                c.execute(
                    "SELECT body FROM traces WHERE run=? AND idx=?", (run, idx)
                ).fetchone()
            )[0]
        )


def check_project(id):
    with db() as c:
        require(c.execute("SELECT 1 FROM projects WHERE id=? AND id NOT IN (SELECT project FROM deleted_projects)", (id,)).fetchone())


def accounting(run):
    with db() as c:
        rows = c.execute(
            "SELECT cost,reservation,usage,status FROM ledger WHERE run=?", (run,)
        ).fetchall()
    return {
        "cost": None if any(r["reservation"] is None and r["cost"] is None for r in rows) else sum(r["cost"] or 0 for r in rows),
        "reserved": sum(r["reservation"] or 0 for r in rows if r["cost"] is None),
        "tokens": sum(
            (json.loads(r["usage"] or "{}") or {}).get("total_tokens", 0) for r in rows
        ),
        "calls": len(rows),
    }


@app.get("/api/products")
def products(project: str = "travel"):
    check_project(project)
    return http_product.catalog(project)


@app.post("/api/products")
def register_product(body: http_product.Registration, project: str = "travel"):
    check_project(project)
    return http_product.register(body, project=project)


@app.post("/api/products/{product_id}/edit")
def edit_product(product_id: str, body: http_product.Registration, project: str = "travel"):
    return http_product.register(body, product_id, project)


@app.post("/api/products/{product_id}/trial")
def trial_product(product_id: str, project: str = "travel"):
    conn, token, revision = http_product.load(product_id, project=project)
    nonce = jobs.uid()
    code = "AL-" + nonce[:6].upper()
    history = []
    for i, user in enumerate([f"请记住本次试聊编号 {code}。只回复“记住了”。", "刚才的试聊编号是什么？请只回复编号。"]):
        result = http_product.exchange(conn, token, user, history, f"trial/{nonce}/{i}")
        history.append({"user":user, "output":result})
    return {"revision":revision,"turns":history, "remembered":history[-1]["output"]["raw"].strip() == code}


@app.get("/api/projects")
def projects(include_deleted: bool = False):
    with db() as c:
        return [dict(r) for r in c.execute(
            "SELECT p.id,p.name,d.project IS NOT NULL AS deleted FROM projects p LEFT JOIN deleted_projects d "
            "ON d.project=p.id WHERE ? OR d.project IS NULL ORDER BY p.rowid", (include_deleted,)
        )]


@app.post("/api/projects")
def add_project(body: Project):
    if not body.name.strip():
        raise ValueError("项目名称不能为空")
    id = jobs.uid()
    with db() as c:
        c.execute("INSERT INTO projects VALUES (?,?)", (id, body.name.strip()))
    return {"id": id}


@app.post("/api/projects/{id}/{action}")
def move_project(id: str, action: Literal["trash", "restore"]):
    with db() as c:
        require(c.execute("SELECT 1 FROM projects WHERE id=?", (id,)).fetchone())
        if action == "trash":
            c.execute("INSERT OR IGNORE INTO deleted_projects VALUES (?)", (id,))
        else:
            c.execute("DELETE FROM deleted_projects WHERE project=?", (id,))
    return {"id": id, "deleted": action == "trash"}


@app.get("/api/scenario-templates")
def scenario_templates():
    return [case for name in ("general-dialogue.json", "dialogue-templates.json", "business-dialogues.json")
            for case in json.loads((ROOT / "datasets" / name).read_text())]


@app.get("/api/scenarios")
def scenarios(project: str = "travel"):
    with db() as c:
        return [
            json.loads(r[0])
            for r in c.execute("SELECT body FROM workspace_scenarios WHERE project=? ORDER BY id", (project,))
        ]


@app.post("/api/scenario-batch")
def import_scripts(body: ScriptBatch, project: str):
    check_project(project)
    cases = {}
    for script in body.scripts:
        # Keep the same content ID for old JSON files without classification.
        missing_tags = {key for key in ("topic", "pressures") if not getattr(script, key)}
        digest = hashlib.sha256(script.model_dump_json(exclude=missing_tags).encode()).hexdigest()[:24]
        case = Scenario(id="script-" + digest, title=script.title, topic=script.topic, pressures=script.pressures, family="imported-dialogues", split="dev",
                        domain="general", difficulty="正常", goal=script.title, persona="产品用户",
                        termination="完成本段对话", source="manual_candidate",
                        turns=[{"text": m.user, "events": m.events, **({"expected": m.expected} if m.expected else {})}
                               for m in script.messages])
        cases[case.id] = dump(case.model_dump())
    return insert_project_cases(project, cases)


@app.post("/api/scenario-templates/import")
def import_templates(body: TemplateSelection, project: str):
    check_project(project)
    catalogue = {s["id"]: s for s in scenario_templates()}
    if set(body.ids) - catalogue.keys():
        raise ValueError("含有找不到的公共模板，请刷新模板库")
    cases = {}
    for key in dict.fromkeys(body.ids):
        case = Scenario.model_validate({**catalogue[key], "id": "tpl-" + key, "family": "tpl-" + catalogue[key]["family"]})
        cases[case.id] = dump(case.model_dump())
    return insert_project_cases(project, cases)


def insert_project_cases(project, cases):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        for key, value in cases.items():
            if project == "travel":
                c.execute("INSERT OR IGNORE INTO scenarios VALUES (?,?)", (key, value))
            else:
                c.execute("INSERT OR IGNORE INTO project_scenarios VALUES (?,?,?)", (project, key, value))
    return {"ids": list(cases)}


@app.post("/api/scenarios")
def save(items: list[Scenario], project: str = "travel"):
    check_project(project)
    if not 1 <= len(items) <= 200:
        raise ValueError("每批允许 1 至 200 个场景")
    if len({s.id for s in items}) != len(items):
        raise ValueError("导入批次存在重复 ID")
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        incoming = {s.id for s in items}
        family_splits = {
            r[0]: r[1]
            for r in c.execute(
                "SELECT json_extract(body,'$.family'),json_extract(body,'$.split'),id FROM workspace_scenarios WHERE project=?", (project,)
            )
            if r[2] not in incoming
        }
        for s in items:
            if family_splits.setdefault(s.family, s.split) != s.split:
                raise ValueError("同一家族必须归入同一个数据划分")
            old = c.execute("SELECT body FROM workspace_scenarios WHERE project=? AND id=?", (project,s.id)).fetchone()
            if old:
                latest = json.loads(old[0])["version"]
                if s.version != latest:
                    raise HTTPException(409, "版本已变化，请重新载入")
                s.version = latest + 1
                c.execute(
                    "INSERT OR IGNORE INTO annotations VALUES (?,?)",
                    (scenario_key("scenario",project,s.id) + str(latest), old[0]),
                )
            if project == "travel":
                c.execute("INSERT OR REPLACE INTO scenarios VALUES (?,?)", (s.id, dump(s.model_dump())))
            else:
                c.execute("INSERT OR REPLACE INTO project_scenarios VALUES (?,?,?)", (project,s.id,dump(s.model_dump())))
    return {"saved": len(items)}


def scenario_key(kind, project, id):
    return f"{kind}:{id}:" if project == "travel" else f"workspace:{project}:{kind}:{id}:"


@app.get("/api/versions/{id}")
def versions(id: str, project: str = "travel"):
    current = get_cases([id],project)[0]
    prefix = scenario_key("scenario",project,id)
    with db() as c:
        history = [
            json.loads(r[0])
            for r in c.execute(
                "SELECT body FROM annotations WHERE substr(id,1,?)=?",
                (len(prefix), prefix),
            )
        ]
        review = c.execute(
            "SELECT body FROM annotations WHERE id=?",
            (scenario_key("scenario-review",project,id)+str(current["version"]),),
        ).fetchone()
    return {
        "versions": sorted(history + [current], key=lambda s: -s["version"]),
        "review": json.loads(review[0]) if review else None,
    }


@app.post("/api/preview")
def preview(s: Scenario):
    return list(states(s))


@app.post("/api/estimate")
def estimate(job: Job):
    return estimate_job(job)


def estimate_job(job: Job, connection=None):
    conf = job.settings.model_dump()
    if workspaces.origin() and (
        conf["mode"] not in ("mock", "http", "example")
        or (conf["judge"] != "rule" and conf["judge_mode"] != "api")
        or (conf["sim"] != "S0" and conf["sim_mode"] != "api")
    ):
        raise ValueError("访客版支持规则演示、公网产品接口，以及自己的远程评委和模拟用户。")
    cases = get_cases(job.scenarios,job.project)
    turns = sum(min(len(s["turns"]), conf["max_turns"]) for s in cases)
    if conf["mode"] == "example":
        if (job.project != "example" or conf["product_id"] != "general-example"
                or conf["sim"] != "S0" or conf["judge"] != "rule"
                or any(case.get("domain") != "general" for case in cases)):
            raise ValueError("通用示例使用本项目的业务场景、固定提问和规则判分。")
        return {"turns": turns, "calls": 0, "estimated_cny": 0, "cap": None, "paid": False}
    if conf["mode"] == "http":
        product = connection if connection is not None else http_product.load(conf["product_id"], project=job.project)[0]
        product = http_product.select_model(product, conf["product_model"])
        if conf["judge"] == "hybrid" or any(c.get("domain") != "general" for c in cases):
            raise ValueError("HTTP 产品请选择通用对话场景，使用业务语义评委或场景规则")
        if len(set(job.scenarios)) != len(job.scenarios):
            raise ValueError("同一次测试不能重复选择相同场景")
        if product.connector == "aichat":
            from adapters.aichat import binary
            binary()
        sim = estimate_roles([("simulator", conf["sim_mode"])] if conf["sim"] != "S0" else [], conf, turns * (2 if conf["sim"] == "S2" else 1))
        judge = estimate_roles([("judge", conf["judge_mode"])] if conf["judge"] == "llm" else [], conf, turns)
        if product.project_key:
            prices(product.model, "api")
        paid_roles = (["agent"] if product.project_key else []) + (["simulator"] if sim["paid"] else []) + (["judge"] if judge["paid"] else [])
        paid = bool(paid_roles)
        return {
            "turns": turns, "calls": sim["calls"] + judge["calls"] + (turns if product.project_key else 0),
            "estimated_cny": None, "simulator_estimated_cny": sim["estimated_cny"],
            "judge_estimated_cny": judge["estimated_cny"],
            **billing_status(paid_roles), "paid": paid, "external_billing": not product.project_key,
        }
    if conf["product_id"]:
        product = next((p for p in http_product.BUILTINS if p["id"] == conf["product_id"]), None)
        if not product or conf["mode"] not in product["modes"]:
            raise ValueError("被测产品与调用方式不匹配")
        if product["domain"] != "*" and any(c.get("domain","travel") != product["domain"] for c in cases):
            raise ValueError("所选场景不适用于此产品")
    if conf["mode"] == "querychat":
        from adapters.querychat import check_installation

        if not cases or any(s.get("domain") != "analytics" for s in cases):
            raise ValueError("QueryChat 需要选择数据分析场景")
        if conf["sim"] != "S0" or conf["judge"] != "rule":
            raise ValueError("QueryChat 使用固定提问和场景人数核对")
        from adapters.querychat import MODEL, PYTHON

        if not conf["querychat_model"]:
            raise ValueError("请为本次 QueryChat 测试选择回答模型")
        if conf["querychat_model"] != MODEL:
            if not PYTHON.is_file():
                raise ValueError("缺少 QueryChat 运行环境")
            prices(conf["querychat_model"], "api")
            return {
                "turns": turns,
                "calls": None,
                "estimated_cny": None,
                "cap": cap(),
                "key_configured": bool(setting("DEEPSEEK_API_KEY")),
                "paid": True,
            }
        check_installation()
        return {
            "turns": turns,
            "calls": None,
            "estimated_cny": 0,
            "cap": cap(),
            "paid": False,
        }
    roles = (
        [("agent", conf["mode"])]
        + ([("simulator", conf["sim_mode"])] if conf["sim"] != "S0" else [])
        + ([("judge", conf["judge_mode"])] if conf["judge"] != "rule" else [])
    )
    return estimate_roles(roles, conf, turns)


def billing_status(roles):
    ceilings = [limit for role in roles if (limit := cap(role)) is not None]
    return {"cap": min(ceilings, default=None), "key_configured": bool(roles) and all(api_key(role) for role in roles)}


def estimate_roles(roles, conf, turns):
    fees = 0.0
    for role, m in roles:
        if m == "api":
            _, name = config(role, m)
            rates = prices(conf["models"].get(role, name), m, role)
            if rates is None:
                if conf["budget"] > 0:
                    raise ValueError("此模型按服务商账单结算。启用人民币预算请先设置评测预算和单价。")
                fees = None
                continue
            if fees is None:
                continue
            inp, _, out = rates
            fees += (
                (2500 * inp + conf["max_output"] * out)
                * turns
                * (1 + conf["retries"])
                / 1e6
            )
    return {
        "turns": turns,
        "calls": sum(m in ("local", "api") for _, m in roles)
        * turns
        * (1 + conf["retries"]),
        "estimated_cny": fees,
        **billing_status([role for role, mode in roles if mode == "api"]),
        "paid": any(m == "api" for _, m in roles),
    }


def require_budget(paid, ceiling, budget, configured):
    if paid and (
        not configured
        or (ceiling is not None and (ceiling <= 0 or budget <= 0))
    ):
        raise HTTPException(403, "付费模式需要本项目的密钥、服务端总授权和本次额度")


@app.post("/api/runs")
def new_run(job: Job):
    check_project(job.project)
    connection = http_product.load(job.settings.product_id, project=job.project) if job.settings.mode == "http" else None
    est = estimate_job(job, connection[0] if connection else None)
    require_budget(est["paid"], est["cap"], job.settings.budget, est.get("key_configured", False))
    if job.settings.mode == "custom":
        from adapters.custom import configured

        if not configured():
            raise ValueError("尚未配置本地自定义适配器")
    from multiturnlens_core.provenance import engine_digest

    settings = job.settings.model_dump()
    settings["engine_sha256"] = engine_digest()
    settings["models"] = {
        role: job.settings.models.get(role, config(role, mode)[1])
        for role, mode in [
            ("agent", settings["mode"]),
            ("simulator", settings["sim_mode"]),
            ("judge", settings["judge_mode"]),
        ]
        if mode in ("local", "api")
    }
    if settings["mode"] == "querychat":
        settings["models"] = {"agent": settings["querychat_model"]}
    if settings["mode"] == "http":
        product, _, revision = connection
        settings.pop("querychat_model", None)
        settings["product_revision"] = revision
        settings["product_name"] = product.name
        chosen = http_product.select_model(product, settings["product_model"])
        settings["model_source"] = "user_provider" if product.connector == "aichat" else "product"
        settings["models"] = {role: name for role, name in settings["models"].items()
                              if (role == "simulator" and settings["sim"] != "S0") or
                              (role == "judge" and settings["judge"] != "rule")}
        if chosen.model:
            settings["models"]["agent"] = chosen.model
    elif settings["product_id"]:
        settings["product_name"] = next(p["name"] for p in http_product.BUILTINS if p["id"] == settings["product_id"])
        if settings["mode"] == "example":
            settings["models"] = {}
    if ((settings["sim"] != "S0" and settings["sim_mode"] == "api")
            or (settings["judge"] != "rule" and settings["judge_mode"] == "api")):
        settings["evaluation_base"] = config("judge", "api")[0]
    cases = get_cases(job.scenarios, job.project)
    if settings["mode"] == "http" and settings["judge"] == "llm":
        cases = prepare_cases(cases)
    return {"id": jobs.enqueue(job.project, settings, cases)}


@app.get("/api/runs")
def runs(project: str = "travel"):
    with db() as c:
        rows = c.execute(
            "SELECT * FROM runs WHERE project=? ORDER BY created DESC,id DESC",
            (project,),
        ).fetchall()
    data = []
    for r in rows:
        tr = traces(r["id"])
        data.append(
            {
                "id": r["id"],
                "status": r["status"],
                "created": r["created"],
                "error": r["error"],
                "config": json.loads(r["config"]),
                "recorded_turns": sum(len(x["turns"]) for x in tr),
                "planned": len(json.loads(r["cases"])),
                "comparison_cases": [{"key": identity(t["scenario"]), "title": t["scenario"]["title"]} for t in tr],
                "stats": aggregate(tr),
                "usage": accounting(r["id"]),
                "latency_ms": round(
                    sum(t["latency_ms"] for x in tr for t in x["turns"])
                    / max(1, sum(len(x["turns"]) for x in tr)),
                    1,
                ),
            }
        )
    return data


@app.get("/api/runs/{run}")
def detail(run: str):
    r = get_run(run)
    data = traces(run)
    cases = json.loads(r["cases"])
    return {
        "id": run,
        "status": r["status"],
        "config": json.loads(r["config"]),
        "cases": cases,
        "batch": batch_summary(cases, data) if len(cases) > 1 else None,
        "error": r["error"],
        "traces": data,
        "usage": accounting(run),
    }


@app.post("/api/runs/{run}/{action}")
def control(run: str, action: Literal["pause", "resume", "cancel"]):
    get_run(run)
    allowed = {
        "pause": ("queued", "running"),
        "cancel": ("queued", "running", "paused", "error", "budget_stop"),
        "resume": ("paused", "budget_stop", "error"),
    }
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        status = c.execute("SELECT status FROM runs WHERE id=?", (run,)).fetchone()[0]
        if status not in allowed[action]:
            raise HTTPException(409, "当前状态不支持此操作")
        c.execute(
            "UPDATE runs SET status=?,error='' WHERE id=?",
            (
                {"pause": "paused", "resume": "queued", "cancel": "cancelled"}[action],
                run,
            ),
        )
    if action == "resume":
        jobs.wake()
    return {"ok": True}


@app.post("/api/import")
def import_trace(body: Import):
    check_project(body.project)
    if body.scenario:
        s = Scenario.model_validate(get_cases([body.scenario],body.project)[0])
    else:
        s = Scenario.model_validate({
            "id":"transcript-"+jobs.uid(), "title":"导入的历史对话", "domain":"general",
            "family":"transcript", "split":"dev", "difficulty":"正常", "goal":"逐轮人工复核历史对话",
            "persona":"产品用户", "source":"manual_candidate", "termination":"原始对话结束",
            "turns":[{"text":m.user,"expected":"请根据实际业务要求人工复核。"} for m in body.messages],
        })
    if len(body.messages) > len(s.turns):
        raise ValueError("导入消息数超过参考路径长度")
    tr = {"scenario": s.model_dump(), "turns": []}
    id = jobs.uid()
    for i, m in enumerate(body.messages):
        tr["turns"].append(
            evaluate_turn(s, i, tr["turns"], DEFAULT, id, m.model_dump())
        )
    tr["result"] = outcome(tr)
    with db() as c:
        c.execute(
            "INSERT INTO runs(id,project,config,cases,status,created) VALUES (?,?,?,?,?,?)",
            (
                id,
                body.project,
                dump({**DEFAULT, "mode": "import"}),
                dump([s.model_dump()]),
                "done",
                jobs.now(),
            ),
        )
        c.execute("INSERT INTO traces VALUES (?,?,?)", (id, 0, dump(tr)))
    return {"id": id}


@app.post("/api/import-batch")
def import_batch(body: TranscriptBatch):
    check_project(body.project)
    if workspaces.origin() and body.judge_mode == "local":
        raise ValueError("在线工作区请选择人工复核或远程评委。")
    paid = body.judge_mode == "api"
    require_budget(paid, cap("judge") if paid else None, body.budget, bool(api_key("judge")) if paid else False)
    cases = []
    transcripts = []
    for item in body.conversations:
        # The authored expectations enter the oracle; assistant messages never do.
        cases.append(Scenario(
            id="transcript-" + jobs.uid(), title=item.title, domain="general", family="transcript",
            split="dev", difficulty="正常", goal="根据本段对话的实际要求核对回答", persona="产品用户",
            turns=[{"text": m.user, "expected": m.expected or
                    "完成本轮请求，保留用户此前仍有效的条件。"}
                   for m in item.messages],
        ).model_dump())
        transcripts.append([m.model_dump(exclude={"expected"}) for m in item.messages])
    settings = {**DEFAULT, "mode": "import", "judge": "rule", "models": {}, "budget": body.budget}
    if body.judge_mode != "review":
        settings.update(judge="llm", judge_mode=body.judge_mode, max_output=1200,
                        models={"judge": config("judge", body.judge_mode)[1]})
        if paid:
            settings["evaluation_base"] = config("judge", "api")[0]
        cases = prepare_cases(cases)
    from multiturnlens_core.provenance import engine_digest
    settings["engine_sha256"] = engine_digest()
    return {"id": jobs.enqueue(body.project, settings, cases, transcripts=transcripts)}


@app.get("/api/report/{run}")
def report(run: str):
    d = detail(run)
    with db() as c:
        d["calls"] = [
            dict(r)
            for r in c.execute(
                "SELECT role,model,usage,request,response,status,reservation,cost FROM ledger WHERE run=? ORDER BY id",
                (run,),
            )
        ]
        d["diagnostics"] = [
            json.loads(r[0])
            for r in c.execute(
                "SELECT body FROM annotations WHERE id LIKE ?", ("fault:" + run + ":%",)
            )
        ]
        d["notes"] = [
            dict(r)
            for r in c.execute(
                "SELECT id,body FROM annotations WHERE id LIKE ?",
                ("note:" + run + ":%",),
            )
        ]
        for diagnostic in d["diagnostics"]:
            diagnostic["calls"] = [
                dict(r)
                for r in c.execute(
                    "SELECT role,model,request,response,usage,status FROM ledger WHERE run=? ORDER BY id",
                    (diagnostic["diagnostic_id"],),
                )
            ]
        d["reviews"] = [
            dict(r) for r in c.execute("SELECT * FROM reviews WHERE run=?", (run,))
        ]
    return JSONResponse(
        d,
        headers={"Content-Disposition": f'attachment; filename="multiturnlens-{run}.json"'},
    )


@app.post("/api/fault/{run}/{idx}")
def fault(run: str, idx: int):
    tr = trace_at(run, idx)
    s = Scenario.model_validate(tr["scenario"])
    cfg = json.loads(get_run(run)["config"])
    visited = tr["turns"]
    if visited and (
        len(visited) < len(s.turns) or visited[-1]["decision"]["verdict"] != "fail"
    ):
        first = next(
            (t["n"] for t in visited if t["decision"]["verdict"] == "fail"), None
        )
        if first:
            s = materialize(s, s.turns[:first], "prefix")
    variants = controls(s)
    diag = "fault-" + jobs.uid()
    reference = {"scenario": s.model_dump(), "turns": visited[: len(s.turns)]}
    original_signature = failure(reference) if reference["turns"] else None
    can_replay = (
        cfg["mode"] in ("local", "mock")
        and cfg["sim"] == "S0"
        and cfg["judge"] == "rule"
        and (cfg["mode"] == "mock" or len(s.turns) <= 8)
    )
    pair = []
    if can_replay and original_signature:
        result = minimize(s, cfg, diag, expected_signature=original_signature)
        pair = [run_sync(v, cfg, diag) for v in variants]
    else:
        result = {
            "available": False,
            "reason": "原记录缺少明确有效的违规，或该配置需要单独的分支重放",
            "attempts": [],
        }
    history_sensitive = bool(
        pair and pair[0]["result"]["verdict"] == "pass" and original_signature
    )
    hypothesis = (
        "相同终态下，完整输入通过而动态路径失败。可检查历史保留范围或中间更新步骤。"
        if history_sensitive
        else "现有对照尚不能区分上下文、输出格式与动作选择的影响。"
    )
    suggestion = (
        "固定模型与业务语料，逐一改变历史窗口或摘要策略，核对同一字段和动作的签名。"
    )
    record = {
        "reference_turns": len(s.turns),
        "controls": [v.model_dump() for v in variants],
        "paired_replays": pair,
        "hypothesis": hypothesis,
        "suggestion": suggestion,
        "observed_signature": original_signature,
        "minimal": result,
        "diagnostic_id": diag,
        "usage": accounting(diag),
    }
    with db() as c:
        c.execute(
            "INSERT OR REPLACE INTO annotations VALUES (?,?)",
            (f"fault:{run}:{idx}:{diag}", dump(record)),
        )
    return record


@app.get("/api/fault/{run}/{idx}")
def previous_diagnostic(run: str, idx: int):
    trace_at(run, idx)
    prefix = f"fault:{run}:{idx}:"
    with db() as c:
        r = c.execute(
            "SELECT body FROM annotations WHERE substr(id,1,?)=? ORDER BY rowid DESC LIMIT 1",
            (len(prefix), prefix),
        ).fetchone()
    return {"record": json.loads(r[0]) if r else None}


@app.get("/api/compare")
def compare_runs(left: str, right: str):
    if left == right:
        raise ValueError("请选择两次不同的测试。")
    a, b = get_run(left), get_run(right)
    if a["project"] != b["project"]:
        raise ValueError("请选择同一项目内的两次运行")
    ac, bc = json.loads(a["config"]), json.loads(b["config"])
    result = compare(traces(left), traces(right))
    result.update(
        left_id=left,
        right_id=right,
        usage=[accounting(left), accounting(right)],
        planned=[len(json.loads(a["cases"])), len(json.loads(b["cases"]))],
        settings_changed={
            k: [ac.get(k), bc.get(k)]
            for k in set(ac) | set(bc)
            if ac.get(k) != bc.get(k)
        },
    )
    return result


@app.post("/api/branch/{run}/{idx}")
def branch(run: str, idx: int, case: Scenario):
    s = trace_at(run, idx)["scenario"]
    if s["family"] != case.family:
        raise ValueError("分支须沿用原案例家族")
    case.id = "branch-" + jobs.uid()
    case.version = 1
    save([case],get_run(run)["project"])
    return {"id": case.id}


@app.get("/api/review")
def queue(project: str = "travel"):
    check_project(project)
    with db() as c:
        rows = [(r["run"], r["idx"], read_trace(c, r["run"], r["body"])) for r in c.execute(
            "SELECT t.* FROM traces t JOIN runs r ON r.id=t.run WHERE r.project=? ORDER BY r.created DESC,t.idx",
            (project,),
        )]
        labels = {
            (r["run"], r["idx"], r["turn"]): dict(r)
            for r in c.execute(
                "SELECT v.* FROM reviews v JOIN runs r ON r.id=v.run WHERE r.project=?",
                (project,),
            )
        }
    items = []
    scores = {k: [] for k in ("rule", "llm", "hybrid")}
    for run, idx, tr in rows:
        for t in tr["turns"]:
            lab = labels.get((run, idx, t["n"]))
            id = f"{run}:{idx}:{t['n']}"
            item = {
                "id": id,
                "run": run,
                "case_index": idx,
                "scenario_id": tr["scenario"]["id"],
                "title": tr["scenario"]["title"],
                "verdict": t["decision"]["verdict"],
                "n": t["n"],
                "user": t["user"],
                "output": t["output"]["raw"],
                "state": t["state"],
                "expected": tr["scenario"]["turns"][t["n"] - 1]["expected"],
                "label": lab,
                "flagged": t["decision"]["verdict"] == "review"
                or t["audit"]["status"] != "valid",
            }
            items.append(item)
            if lab and t["audit"]["status"] == "valid":
                for k, d in [
                    ("rule", t["rule"]),
                    ("llm", t["decision"].get("judge")),
                    (
                        "hybrid",
                        t["decision"] if t["decision"]["source"] == "hybrid" else None,
                    ),
                ]:
                    if d:
                        scores[k].append(
                            {"reference": lab["label"], "prediction": d["verdict"]}
                        )
    return {
        "items": sorted(items, key=lambda x: (bool(x["label"]), not x["flagged"])),
        "metrics": {k: calibration_metrics(v) for k, v in scores.items()},
    }


@app.post("/api/review/{run}/{idx}/{turn}")
def review(run: str, idx: int, turn: int, label: Label):
    tr = trace_at(run, idx)
    if not 1 <= turn <= len(tr["turns"]):
        raise ValueError("轮次无效")
    with db() as c:
        c.execute(
            "INSERT OR REPLACE INTO reviews VALUES (?,?,?,?,?,?)",
            (run, idx, turn, label.label, label.note, label.reviewer),
        )
    return {"ok": True}


@app.get("/api/studies")
def studies(project: str = "travel"):
    if workspaces.origin() or project != "travel":
        return {}
    files = {
        "meta": "meta_summary.json",
        "mock": "mock/summary.json",
        "local": "local/summary.json",
        "simulator": "simulator_summary.json",
        "session": "session-simulator/summary.json",
        "efficiency": "efficiency/summary.json",
    }
    return {
        k: json.loads((ROOT / "reports" / v).read_text())
        for k, v in files.items()
        if (ROOT / "reports" / v).exists()
    }


class EvaluationModelAccess(BaseModel):
    key: SecretStr = Field(max_length=5000)
    limit: float | None = Field(default=None, ge=0, le=10000, allow_inf_nan=False)
    base: str = Field(default="https://api.deepseek.com", max_length=512)
    model: str = Field(default="deepseek-flash", pattern=r"^[A-Za-z0-9._:/-]{1,120}$")
    input_rate: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    output_rate: float | None = Field(default=None, gt=0, allow_inf_nan=False)


@app.post("/api/visitor/model", include_in_schema=False)
@app.post("/api/evaluation-model")
def save_evaluation_model(body: EvaluationModelAccess):
    key = body.key.get_secret_value().strip()
    if not key:
        workspaces.save_model_access(None)
        return {"configured": False}
    if body.limit is not None and body.limit <= 0:
        raise ValueError("请填写工作区累计额度。")
    base = body.base.strip().rstrip("/").removesuffix("/chat/completions").rstrip("/")
    url = urlsplit(base)
    if (url.scheme != "https" or not url.hostname or url.username is not None or url.password is not None
            or url.query or url.fragment or any(ch.isspace() for ch in base) or chr(92) in base
            or (workspaces.origin() and url.port not in (None, 443))):
        raise ValueError("请输入服务商提供的 HTTPS Chat Completions 接口地址。")
    if url.path.endswith(("/responses", "/messages")):
        raise ValueError("此处需要服务商的 Chat Completions 接口地址。")
    builtin_rates = base == "https://api.deepseek.com" and body.model in ("deepseek-flash", "deepseek-v4-pro")
    profile = {"key": key, "base": base, "model": body.model, "limit": body.limit}
    if body.limit is None and body.input_rate is None and body.output_rate is None:
        profile["billing"] = "provider"
    elif body.limit is None:
        raise ValueError("请为单价设置对应的预算上限。")
    elif body.input_rate is not None and body.output_rate is not None:
        profile["rates"] = [body.input_rate, body.input_rate, body.output_rate]
    elif not builtin_rates or body.input_rate is not None or body.output_rate is not None:
        raise ValueError("请填写该模型每百万输入和输出 token 的人民币单价。")
    workspaces.save_model_access(profile)
    return {"configured": True}


@app.get("/api/config")
def configs():
    profile = workspaces.model_access()
    return {
        "evaluation_model": {k: profile[k] for k in ("base", "model", "limit", "rates", "billing") if k in profile},
        "hosted": bool(workspaces.origin()),
        "profiles": {
            m: {r: config(r, m)[1] for r in ("agent", "judge", "simulator")}
            for m in ("local", "api")
        },
        "total_cap": cap("judge"),
        "key_configured": bool(api_key("judge")),
    }


@app.post("/api/probe/{kind}")
def probe(
    kind: Literal["mock", "local", "api", "tau", "zhida"],
    case: Literal["withdrawn", "confirmed"] = "withdrawn",
    policy: Literal["respect_latest", "stale"] = "respect_latest",
):
    if workspaces.origin() and kind != "mock":
        raise ValueError("本机服务探测仅在本地工作台可用。")
    if kind == "tau":
        from adapters.tau_airline import run_airline

        try:
            return run_airline(case=case, policy=policy)
        except RuntimeError as e:
            raise ValueError(str(e)) from None
    if kind == "zhida":
        from adapters.zhida import run_zhida

        try:
            return run_zhida(["如何理解化学平衡？", "只根据课程资料回答"])
        except (RuntimeError, FileNotFoundError) as e:
            raise ValueError(str(e)) from None
    if kind == "mock":
        return {
            "status": "ok",
            "example": __import__("adapters.travel", fromlist=["memory"]).memory(
                ["目的地为大阪，预算为3000元。"], "T2"
            ),
        }
    base, model = config("agent", kind)
    key = setting("DEEPSEEK_API_KEY") if kind == "api" else None
    if kind == "api" and not key:
        raise ValueError("当前项目尚未配置 API Key")
    try:
        with httpx.Client(timeout=8, trust_env=False) as c:
            r = c.get(
                base + "/models",
                headers={"Authorization": "Bearer " + key} if key else {},
            )
            r.raise_for_status()
            ids = [v["id"] for v in r.json()["data"]]
            return {
                "status": "ok" if model in ids else "model_not_listed",
                "configured": model,
                "models": ids,
            }
    except (httpx.HTTPError, ValueError, KeyError):
        raise ValueError("模型目录访问失败，请检查服务端地址和配置") from None


@app.get("/api/note/{run}/{idx}")
def get_note(run: str, idx: int):
    with db() as c:
        r = c.execute(
            "SELECT body FROM annotations WHERE id=?", (f"note:{run}:{idx}",)
        ).fetchone()
    return {"note": r[0] if r else ""}


class Note(BaseModel):
    note: str = Field(max_length=5000)


@app.post("/api/note/{run}/{idx}")
def add_note(run: str, idx: int, n: Note):
    trace_at(run, idx)
    with db() as c:
        c.execute(
            "INSERT OR REPLACE INTO annotations VALUES (?,?)",
            (f"note:{run}:{idx}", n.note),
        )
    return {"ok": True}


def study_rows(filename):
    if workspaces.origin():
        return []
    path = ROOT / "reports" / filename
    if not path.is_file():
        return []
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return json.loads(path.read_text())


def packets(study):
    if study == "e3":
        histories = {x["id"]: x for x in study_rows("simulator_blind_histories.jsonl")}
        return [
            {**p, "history": histories.get(p["id"])}
            for p in study_rows("simulator_blind_packets.jsonl")
        ]
    if study == "e5":
        return [{**x, "id": x["blind_id"]} for x in study_rows("efficiency/blind_review.json")]
    raise ValueError("未知研究")


@app.get("/api/blind/{study}")
def blinded(study: Literal["e3", "e5"]):
    pack = packets(study)
    with db() as c:
        refs = {
            r[0].split(":")[-1]: json.loads(r[1])
            for r in c.execute(
                "SELECT id,body FROM annotations WHERE id LIKE ?",
                ("blind:" + study + ":%",),
            )
        }
    metrics = {}
    if study == "e3":
        predictions = study_rows("simulator_judgments.jsonl")
        for mode in ("rule", "llm", "hybrid"):
            metrics[mode] = calibration_metrics(
                [
                    {
                        "reference": refs[p["id"]]["label"],
                        "prediction": p["predictions"][mode],
                    }
                    for p in predictions
                    if p["id"] in refs
                ]
            )
    confirmed = {}
    if study == "e5":
        index = study_rows("efficiency/review_index.json")
        for group in {x["group"] for x in index}:
            ids = {x["blind_id"] for x in index if x["group"] == group}
            chosen = [refs[i] for i in ids if i in refs]
            confirmed[group] = {
                "reviewed": len(chosen),
                "eligible": len(ids),
                "confirmed_defects": len(
                    {
                        x["defect_id"]
                        for x in chosen
                        if x["label"] == "fail" and x.get("defect_id")
                    }
                )
                if chosen
                else None,
            }
    return {
        "items": [{"packet": p, "label": refs.get(p["id"])} for p in pack],
        "metrics": metrics,
        "labels": refs,
        "confirmed": confirmed,
    }


@app.post("/api/blind/{study}/{id}")
def blind_label(study: Literal["e3", "e5"], id: str, label: BlindLabel):
    if study == "e5" and label.label == "fail" and not label.defect_id.strip():
        raise ValueError("E5 需要复核后统一的缺陷编号")
    p = require(next((p for p in packets(study) if p["id"] == id), None))
    content = (
        [p["user_text"], p["agent_text"]]
        if study == "e3"
        else [v for row in p["dialogue"] for v in (row["user"], row["assistant"])]
    )
    if not any(label.evidence in s for s in content):
        raise ValueError("引文必须出现在此条原始对话中")
    with db() as c:
        c.execute(
            "INSERT OR REPLACE INTO annotations VALUES (?,?)",
            (f"blind:{study}:{id}", dump(label.model_dump())),
        )
    return {"ok": True}


@app.get("/api/scenario-review/{id}")
def scenario_review(id: str, project: str = "travel"):
    s = get_cases([id],project)[0]
    with db() as c:
        r = c.execute(
            "SELECT body FROM annotations WHERE id=?",
            (scenario_key("scenario-review",project,id)+str(s["version"]),),
        ).fetchone()
    return {"review": json.loads(r[0]) if r else None}


@app.post("/api/scenario-review/{id}")
def store_scenario_review(id: str, label: Label, project: str = "travel"):
    s = get_cases([id],project)[0]
    with db() as c:
        c.execute(
            "INSERT OR REPLACE INTO annotations VALUES (?,?)",
            (scenario_key("scenario-review",project,id)+str(s["version"]), dump(label.model_dump())),
        )
    return {"ok": True}


dist = ROOT / "frontend/dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True), name="console")
