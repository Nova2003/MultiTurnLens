"""JSON chat products. Only the registration form sets destinations and credentials."""

import ipaddress
import json
import os
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from adapters.model import BudgetStop, setting
from adapters.public_http import PublicTransport, check_target
from multiturnlens_core import workspaces
from multiturnlens_core.storage import db, dbpath, dump

BUILTINS = [
    {"id": "general-example", "name": "通用助手（示例）", "domain": "general", "modes": ["example"]},
    {
        "id": "travel",
        "name": "自建旅行助手",
        "domain": "travel",
        "modes": ["mock", "local", "api"],
    },
    {
        "id": "querychat",
        "name": "QueryChat",
        "domain": "analytics",
        "modes": ["querychat"],
    },
    {"id": "custom", "name": "本地 Python 适配器", "domain": "*", "modes": ["custom"]},
]
PATH = r"^[\w-]+(?:\.[\w-]+)*$"


def at(obj, path):
    for key in path.split("."):
        if isinstance(obj, list) and key.isdigit() and int(key) < len(obj):
            obj = obj[int(key)]
        elif isinstance(obj, dict) and key in obj:
            obj = obj[key]
        else:
            raise ValueError(f"找不到 JSON 字段 {path}")
    return obj


def reply_text(data, path):
    value = at(data, path)
    if path == "output" and data.get("object") == "response" and isinstance(value, list):
        # Responses API can interleave reasoning and tool calls with assistant messages.
        value = "".join(
            part["text"]
            for item in value
            if isinstance(item, dict)
            and item.get("type") == "message"
            and item.get("role") == "assistant"
            and isinstance(item.get("content"), list)
            for part in item["content"]
            if isinstance(part, dict)
            and part.get("type") == "output_text"
            and isinstance(part.get("text"), str)
        )
    if not isinstance(value, str) or not value.strip() or len(value) > 100_000:
        raise ValueError("回复字段需要是非空文本，最多 100000 个字符")
    return value


def check_url(url):
    parts = urlsplit(url)
    try:
        addr = ipaddress.ip_address(parts.hostname or "")
    except ValueError:
        addr = None
    local = parts.hostname == "localhost" or bool(addr and addr.is_loopback)
    if (
        not parts.hostname
        or parts.username
        or parts.password
        or parts.query
        or parts.fragment
        or (addr and (addr.is_link_local or addr.is_unspecified or addr.is_multicast))
        or parts.scheme not in ({"https", "http"} if local else {"https"})
    ):
        raise ValueError("请输入 HTTPS 接口或本机 HTTP 接口。凭据请填到密钥栏。")
    _ = parts.port
    if workspaces.origin() and (parts.scheme != "https" or local or (addr and not addr.is_global)):
        raise ValueError("访客版只支持公网 HTTPS 接口。")
    return url


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=70)
    endpoint: str = Field(max_length=600)
    connector: Literal["http", "aichat"] = "http"
    project_key: bool = False
    protocol: Literal["messages", "history", "session"] = "messages"
    message_field: str = Field(default="message", pattern=r"^[\w-]+$", max_length=70)
    history_field: str = Field(default="messages", pattern=r"^[\w-]+$", max_length=70)
    session_field: str = Field(default="session_id", pattern=r"^[\w-]+$", max_length=70)
    session_path: str = Field(default="session_id", pattern=PATH, max_length=160)
    reply_path: str = Field(
        default="choices.0.message.content", pattern=PATH, max_length=160
    )
    model: str = Field(default="", max_length=160)
    state_url: str = Field(default="", max_length=600)

    @field_validator("endpoint")
    @classmethod
    def endpoint_url(cls, url):
        return check_url(url)

    @model_validator(mode="after")
    def validate_mapping(self):
        if self.project_key and (
            self.connector != "aichat"
            or self.endpoint.rstrip("/")
            not in ("https://api.deepseek.com", "https://api.deepseek.com/v1")
        ):
            raise ValueError("项目 DeepSeek 密钥只能用于 AIChat 的官方 DeepSeek 配置")
        if self.connector == "aichat":
            if not self.model or self.model == "default":
                raise ValueError("请输入模型服务提供的具体模型 ID")
            if self.endpoint.rstrip("/").endswith("/chat/completions"):
                raise ValueError("模型服务地址应为 Base URL，请去掉 /chat/completions")
            if self.state_url or self.protocol != "messages":
                raise ValueError("此 AIChat 接入使用消息列表和文本回复")
        names = (
            [self.history_field]
            if self.protocol == "messages"
            else [
                self.message_field,
                self.session_field
                if self.protocol == "session"
                else self.history_field,
            ]
        )
        if len(names) != len(set(names)) or (self.model and "model" in names):
            raise ValueError("请求中的字段名不能重复")
        if self.state_url:
            target = urlsplit(check_url(self.state_url))
            chat = urlsplit(self.endpoint)
            if (target.scheme, target.netloc) != (chat.scheme, chat.netloc):
                raise ValueError("测试业务状态接口需要与对话接口同源")
        return self


class Registration(Connection):
    expected_revision: int | None = Field(default=None, ge=1)
    clear_token: bool = False
    token: str = Field(default="", max_length=5000)


def catalog(project="travel"):
    with db() as c:
        rows = c.execute(
            "SELECT p.* FROM product_versions p JOIN (SELECT product_id, MAX(revision) AS revision FROM product_versions GROUP BY product_id) latest USING(product_id,revision) JOIN project_products owners ON owners.product_id=p.product_id WHERE owners.project=? ORDER BY p.rowid",
            (project,),
        ).fetchall()
        modes = {
            r[0]
            for r in c.execute(
                "SELECT DISTINCT json_extract(config,'$.mode') FROM runs WHERE project=?",
                (project,),
            )
        }
    builtins = [
        {**p, "configured_model": setting("DEEPSEEK_QUERYCHAT_MODEL") or None}
        if p["id"] == "querychat"
        else p
        for p in BUILTINS
        if p["id"] != "general-example" and (project == "travel" or modes.intersection(p["modes"]))
    ]
    if workspaces.origin():
        builtins = [{**p, "modes": ["mock"]} for p in builtins if p["id"] == "travel"]
    if project == "example":
        builtins = [p for p in BUILTINS if p["id"] == "general-example"]
    return builtins + [
        {
            "id": r["product_id"],
            "revision": r["revision"],
            "domain": "general",
            "modes": ["http"],
            "has_token": bool(r["secret_id"]),
            **json.loads(r["body"]),
        }
        for r in rows
    ]


def secret_dir():
    return dbpath().parent / "product-keys"


def register(form, product_id=None, project="travel"):
    if workspaces.origin():
        if form.connector != "http" or form.project_key:
            raise ValueError("访客版请使用产品的 HTTPS 接口及自己的密钥。")
        check_target(form.endpoint)
    if form.project_key and form.token:
        raise ValueError("请选择一种密钥来源")
    body = form.model_dump(exclude={"token", "expected_revision", "clear_token"})
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        old = None
        if product_id:
            if not c.execute(
                "SELECT 1 FROM project_products WHERE project=? AND product_id=?",
                (project, product_id),
            ).fetchone():
                raise ValueError("此产品不在当前项目中")
            old = c.execute(
                "SELECT * FROM product_versions WHERE product_id=? ORDER BY revision DESC LIMIT 1",
                (product_id,),
            ).fetchone()
            if old is None:
                raise ValueError("找不到待更新的产品")
            if (
                form.expected_revision is not None
                and form.expected_revision != old["revision"]
            ):
                raise ValueError("其他窗口已更新产品配置，请重新载入后编辑")
        product_id = product_id or uuid4().hex[:12]
        if not old:
            c.execute(
                "INSERT INTO project_products VALUES (?,?)", (project, product_id)
            )
        revision = old["revision"] + 1 if old else 1
        secret_id = (
            old["secret_id"]
            if old
            and json.loads(old["body"])["endpoint"] == form.endpoint
            and json.loads(old["body"]).get("connector", "http") == form.connector
            else ""
        )
        if form.clear_token or form.project_key:
            secret_id = ""
        if form.token:
            secret_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
            secret_id = uuid4().hex
            with open(
                secret_dir() / secret_id,
                "x",
                opener=lambda path, flags: os.open(path, flags, 0o600),
            ) as f:
                f.write(form.token)
        c.execute(
            "INSERT INTO product_versions VALUES (?,?,?,?)",
            (product_id, revision, dump(body), secret_id),
        )
    return {"id": product_id, "revision": revision}


def load(product_id, revision=None, project=None):
    with db() as c:
        if (
            project is not None
            and not c.execute(
                "SELECT 1 FROM project_products WHERE project=? AND product_id=?",
                (project, product_id),
            ).fetchone()
        ):
            raise ValueError("此产品不在当前项目中")
        row = c.execute(
            "SELECT * FROM product_versions WHERE product_id=? AND (? IS NULL OR revision=?) ORDER BY revision DESC LIMIT 1",
            (product_id, revision, revision),
        ).fetchone()
    if not row:
        raise ValueError("找不到产品配置，请先在 Agent 接入中保存产品")
    token = (secret_dir() / row["secret_id"]).read_text() if row["secret_id"] else ""
    return Connection.model_validate_json(row["body"]), token, row["revision"]


def select_model(conn, override):
    if override is None:
        return conn
    if not override.strip():
        raise ValueError("请输入本次请求的模型 ID")
    return Connection.model_validate({**conn.model_dump(), "model": override})


def request_json(client, method, url, **kwargs):
    try:
        with client.stream(method, url, **kwargs) as resp:
            if not resp.is_success:
                hints = {
                    401: "请确认填写的是这个产品的测试密钥",
                    403: "请确认该密钥有调用此接口的权限",
                    404: "请核对产品完整的接口地址和路径",
                    405: "请向产品方确认接口支持的请求方式",
                    422: "请核对字段名，以及产品是否另有必填参数",
                }
                hint = hints.get(resp.status_code, "")
                raise ValueError(
                    f"产品接口返回 HTTP {resp.status_code}"
                    + (f"，{hint}" if hint else "")
                )
            if (
                resp.headers.get("content-type", "").split(";")[0].strip().lower()
                == "text/event-stream"
            ):
                raise ValueError(
                    "产品返回了流式内容，请向产品方索取一次返回完整 JSON 的调用方式"
                )
            body = bytearray()
            for chunk in resp.iter_bytes():
                body.extend(chunk)
                if len(body) > 2_000_000:
                    raise ValueError("接口响应超过 2 MB")
            return json.loads(body)
    except (httpx.HTTPError, UnicodeError, json.JSONDecodeError) as e:
        raise ValueError("接口未返回可读取的 JSON，请核对地址、连接及响应格式") from e


def exchange(conn, token, user, history, key, *, budget=0, run=None):
    previous = [
        m
        for t in history
        for m in [
            {"role": "user", "content": t["user"]},
            {"role": "assistant", "content": t["output"]["raw"]},
        ]
    ]
    messages = [*previous, {"role": "user", "content": user}]
    if conn.connector == "aichat":
        from adapters.aichat import complete

        raw, reported, payload = complete(
            conn, token, messages, run or key.rsplit("/", 1)[0], budget
        )
        info = {
            "protocol": "messages",
            "previous_turns": len(history),
            "request": payload,
            "requested_model": conn.model,
            "reported_model": reported,
            "provider_base": conn.endpoint,
        }
        return {"raw": raw, "action": None, "fields": {}, "tools": [], "internal": info}
    session = history[-1]["output"]["internal"].get("session") if history else None
    if conn.protocol == "messages":
        payload = {conn.history_field: messages}
    else:
        payload = {conn.message_field: user}
        if conn.protocol == "history":
            payload[conn.history_field] = previous
        elif history:
            if session is None:
                raise ValueError("缺少上一轮会话编号")
            payload[conn.session_field] = session
    if conn.model:
        payload["model"] = conn.model
    headers = {"Authorization": "Bearer " + token} if token else {}
    with httpx.Client(
        headers=headers,
        transport=PublicTransport(limits=httpx.Limits(max_keepalive_connections=0)) if workspaces.origin() else None,
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(120, connect=10),
    ) as client:
        data = request_json(
            client,
            "POST",
            conn.endpoint,
            json=payload,
            headers={"Idempotency-Key": key},
        )
        raw = reply_text(data, conn.reply_path)
        if conn.protocol == "session":
            try:
                session = at(data, conn.session_path)
            except ValueError:
                if session is None:
                    raise
            if (
                not isinstance(session, (int, str))
                or isinstance(session, bool)
                or not str(session).strip()
            ):
                raise ValueError("接口需要返回有效的会话编号")
        info = {
            "protocol": conn.protocol,
            "previous_turns": len(history),
            "request": payload,
            "session": session,
            "requested_model": conn.model or None,
            "reported_model": data.get("model")
            if isinstance(data, dict) and isinstance(data.get("model"), str)
            else None,
        }
        if conn.state_url:
            try:
                info["business_state"] = request_json(client, "GET", conn.state_url)
            except ValueError as exc:
                info["state_error"] = str(exc)
    return {"raw": raw, "action": None, "fields": {}, "tools": [], "internal": info}


def saved_user_prompt(run, case_id, n, generate):
    # A resumed run must send and record the exact question paired with its delivery.
    key = f"user-prompt:{run}:{case_id}:{n}"
    with db() as c:
        row = c.execute("SELECT body FROM annotations WHERE id=?", (key,)).fetchone()
    if row:
        return json.loads(row["body"])
    prompt = generate()
    with db() as c:
        c.execute("INSERT OR IGNORE INTO annotations(id,body) VALUES (?,?)", (key, dump(prompt)))
        return json.loads(c.execute("SELECT body FROM annotations WHERE id=?", (key,)).fetchone()["body"])


def deliver(user, history, settings, run, case_id, n):
    conn, token, _ = load(settings["product_id"], settings["product_revision"])
    conn = select_model(conn, settings.get("product_model"))
    key = f"{run}/{case_id}/{n}"
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        row = c.execute(
            "SELECT output FROM product_deliveries WHERE id=?", (key,)
        ).fetchone()
        if row:
            if row["output"] is None:
                raise ValueError(
                    "上一请求的交付结果未确认。请核对对方记录后新建测试，以免重复操作。"
                )
            return json.loads(row["output"])
        c.execute("INSERT INTO product_deliveries VALUES (?,NULL)", (key,))
    if conn.connector == "aichat":
        try:
            result = exchange(
                conn,
                token,
                user,
                history,
                key,
                budget=settings.get("budget", 0),
                run=run,
            )
        except BudgetStop:
            with db() as c:
                c.execute(
                    "DELETE FROM product_deliveries WHERE id=? AND output IS NULL",
                    (key,),
                )
            raise
    else:
        result = exchange(conn, token, user, history, key)
    with db() as c:
        c.execute(
            "UPDATE product_deliveries SET output=? WHERE id=?", (dump(result), key)
        )
    return result


def grade(turn, output):
    checks = []
    if turn.reply_equals is not None:
        expected = turn.reply_equals.strip()
        actual = output["raw"].strip()
        checks.append(("回复全文", expected, actual, expected == actual))
    if turn.state_field:
        info = output.get("internal") or {}
        try:
            value = at(info["business_state"], turn.state_field)
            matches = (
                type(value) is type(turn.state_value) and value == turn.state_value
            )
            checks.append((turn.state_field, turn.state_value, value, matches))
        except (KeyError, ValueError):
            checks.append((turn.state_field, turn.state_value, "待核实", None))
    failures = [
        {"code": "与场景要求不符", "key": k, "expected": e, "observed": v}
        for k, e, v, match in checks
        if match is False
    ]
    pending = not checks or any(match is None for *_, match in checks)
    verdict = "fail" if failures else "review" if pending else "pass"
    reason = {
        "pass": "已满足本轮配置的核对规则",
        "fail": "实际证据与本轮预期不一致",
        "review": "需要按场景要求复核回复",
    }[verdict]
    if any(match is None for *_, match in checks):
        reason += "。业务状态待核实"
    return {
        "verdict": verdict,
        "criterion": turn.expected,
        "condition": reason,
        "evidence": output["raw"],
        "violations": failures,
        "checks": [
            {
                "field": k,
                "expected": e,
                "actual": v,
                "verdict": "review" if match is None else "pass" if match else "fail",
            }
            for k, e, v, match in checks
        ],
    }
