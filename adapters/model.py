"""A single, budgeted transport for all model roles. No scenario-controlled URLs."""

import json
import math
import time
from threading import BoundedSemaphore
from urllib.parse import urlparse

import httpx
from dotenv import dotenv_values

from multiturnlens_core.storage import ROOT, db, dump, workspace_env


class ModelError(ValueError):
    pass


class BudgetStop(ModelError):
    pass


# Explicit process settings win. Local file edits take effect on the next paid request.
def setting(name, default=None):
    value = workspace_env(name)
    if value is not None:
        return value
    values = dotenv_values(ROOT / ".env", interpolate=False)
    legacy = name.replace("MULTITURNLENS_", "AGENTLENS_", 1)
    return values.get(name, values.get(legacy, default))


def charge_for(usage, rates):
    if not all(
        type(usage.get(k)) is int and usage[k] >= 0
        for k in ("prompt_tokens", "completion_tokens")
    ):
        return None
    inp, hit, out = rates
    prompt = usage["prompt_tokens"]
    cached = min(prompt, max(0, int(usage.get("prompt_cache_hit_tokens") or 0)))
    return (
        (prompt - cached) * inp + cached * hit + usage["completion_tokens"] * out
    ) / 1e6


def config(role, mode):
    local = mode == "local"
    prefix = "LOCAL_" if local else "DEEPSEEK_"
    base = setting(
        prefix + "BASE_URL",
        "http://127.0.0.1:8099/v1" if local else "https://api.deepseek.com",
    ).rstrip("/")
    u = urlparse(base)
    if (
        u.username
        or u.password
        or u.query
        or u.fragment
        or (
            local
            and (
                u.scheme != "http"
                or u.hostname not in ("127.0.0.1", "::1", "localhost")
            )
        )
        or (not local and u.scheme != "https")
    ):
        raise ModelError("模型地址配置不符合本地或 HTTPS 接入要求")
    model = setting(
        prefix + role.upper() + "_MODEL",
        setting(prefix + "MODEL", "qwen-local" if local else "deepseek-flash"),
    )
    return base, model


def prices(model, mode):
    if mode == "local":
        return (0.0, 0.0, 0.0)
    rates = {"deepseek-flash": (2, 0.04, 8), "deepseek-v4-pro": (9, 0.30, 27)}
    if model in rates and config("agent", mode)[0] == "https://api.deepseek.com":
        return rates[model]
    try:
        vals = [
            float(setting(k, ""))
            for k in ("MODEL_INPUT_CNY", "MODEL_CACHE_CNY", "MODEL_OUTPUT_CNY")
        ]
    except (ValueError, KeyError):
        raise ModelError("自定义服务需要配置每百万 token 人民币定价")
    if (
        not all(math.isfinite(v) and v >= 0 for v in vals)
        or min(vals[0], vals[2]) <= 0
        or vals[1] > vals[0]
    ):
        raise ModelError("定价无效")
    return tuple(vals)


def cap():
    raw = setting("MULTITURNLENS_TOTAL_CNY", "0").strip()
    if raw.lower() == "unlimited":
        if config("agent", "api")[0] != "https://api.deepseek.com":
            raise BudgetStop("unlimited 仅适用于已授权的 DeepSeek 官方地址")
        return None
    value = float(raw)
    if not math.isfinite(value) or value < 0:
        raise BudgetStop("总预算配置无效")
    return value


def reserve(run, role, model, limit, amount, request, local):
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        ceiling = None if local else cap()
        if not local and (ceiling is not None or (limit is not None and limit > 0)):
            total, one = c.execute(
                "SELECT coalesce(sum(coalesce(cost,reservation)),0),coalesce(sum(CASE WHEN run=? THEN coalesce(cost,reservation) ELSE 0 END),0) FROM ledger",
                (run,),
            ).fetchone()
            if (ceiling is not None and (not limit or total + amount > ceiling)) or (
                limit is not None and limit > 0 and one + amount > limit
            ):
                raise BudgetStop("金额预留超过已授权的任务或总预算")
        return c.execute(
            "INSERT INTO ledger(run,role,model,reservation,request,status) VALUES (?,?,?,?,?,'reserved')",
            (run, role, model, amount, dump(request)),
        ).lastrowid


_slot = BoundedSemaphore(1)


def call(role, messages, settings, run, mode):
    content, _ = call_with_receipt(role, messages, settings, run, mode)
    return content


def call_with_receipt(role, messages, settings, run, mode):
    with _slot:
        return _dispatch(role, messages, settings, run, mode)


def _dispatch(role, messages, settings, run, mode):
    base, model = config(role, mode)
    model = settings.get("models", {}).get(role, model)
    local = mode == "local"
    ceiling = None if local else cap()
    if not local and ceiling is not None and (ceiling <= 0 or settings["budget"] <= 0):
        raise BudgetStop("付费额度为零")
    key = "" if local else setting("DEEPSEEK_API_KEY", "")
    if not local and not key:
        raise ModelError("尚未配置当前项目的 API 密钥")
    inp, hit, out = prices(model, mode)
    n = settings["max_output"]
    # UTF-8 bytes plus generous chat-template overhead; bound both context and generation.
    bound = (
        len(json.dumps(messages, ensure_ascii=False).encode())
        + len(messages) * 128
        + 1024
    )
    amount = (bound * inp + n * out) / 1e6
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": n,
        "temperature": 0,
        "stream": False,
    }
    if local:
        payload["seed"] = settings.get("seed", 41)
    if not local and base == "https://api.deepseek.com":
        payload["thinking"] = {"type": "disabled"}
    for attempt in range(settings.get("retries", 0) + 1):
        entry = reserve(run, role, model, settings["budget"], amount, payload, local)
        try:
            with httpx.Client(
                timeout=90, trust_env=False, follow_redirects=False
            ) as client:
                resp = client.post(
                    base + "/chat/completions",
                    json=payload,
                    headers={"Authorization": "Bearer " + key} if key else {},
                )
                resp.raise_for_status()
                data = resp.json()
            usage = data.get("usage") or {}
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("缺少文本输出")
            charge = charge_for(usage, (inp, hit, out))
            with db() as c:
                c.execute(
                    "UPDATE ledger SET status='returned',cost=?,usage=?,response=? WHERE id=?",
                    (charge, dump(usage), dump(data), entry),
                )
            reported = data.get("model")
            return content, {
                "kind": "model", "mode": mode, "requested_model": model,
                "reported_model": reported if isinstance(reported, str) and reported.strip() else None,
                "call_id": entry,
            }
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
            # A timed-out request may have been billed. Keep its reservation.
            with db() as c:
                c.execute("UPDATE ledger SET status='uncertain' WHERE id=?", (entry,))
            if attempt == settings.get("retries", 0):
                raise ModelError(
                    f"模型请求未完成（{type(exc).__name__}），已保留费用预留"
                ) from None
            time.sleep(0.2)


def json_object(text):
    try:
        s = text.strip()
        if s.startswith("```"):
            s = s.split("\n", 1)[-1].rsplit("```", 1)[0]
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else {}
    except (TypeError, ValueError):
        return {}
