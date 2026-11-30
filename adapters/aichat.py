"""Run the installed upstream AIChat with the model chosen for this connection."""

import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

from adapters.model import BudgetStop, cap, charge_for, prices, reserve, setting
from multiturnlens_core.storage import ROOT, db, dump

MAX_OUTPUT = 600
OFFICIAL = "https://api.deepseek.com"


def binary():
    bundled = ROOT / "runtime/aichat/aichat"
    program = str(bundled) if bundled.is_file() else shutil.which("aichat")
    if not program:
        raise ValueError(
            "本机尚未安装 AIChat。可安装 aichat 或直接接入已部署的产品接口。"
        )
    return program


def complete(connection, token, messages, run, budget):
    model = connection.model
    endpoint = connection.endpoint.rstrip("/")
    official = endpoint in (OFFICIAL, OFFICIAL + "/v1")
    if connection.project_key:
        if not official:
            raise ValueError("项目 DeepSeek 密钥只能用于官方 DeepSeek 服务")
        token = setting("DEEPSEEK_API_KEY")
        if not token:
            raise ValueError("项目尚未配置 DeepSeek 密钥")
        limit = cap()
        if limit is not None and limit <= 0:
            raise BudgetStop("项目 DeepSeek 额度为零")
    # A private profile has no external tools, sessions or user-wide configuration.
    api_name = "upstream"
    body = {"max_tokens": MAX_OUTPUT}
    if official:
        body["thinking"] = {"type": "disabled"}
    profile = {
        "model": f"{api_name}:{model}",
        "save": False,
        "temperature": 0,
        "clients": [
            {
                "type": "openai-compatible",
                "name": api_name,
                "api_base": endpoint,
                "models": [{"name": model}],
                "patch": {"chat_completions": {".*": {"body": body}}},
            }
        ],
    }
    payload = {
        "model": f"{api_name}:{model}",
        "messages": messages,
        "max_tokens": MAX_OUTPUT,
        "stream": False,
    }
    with tempfile.TemporaryDirectory(prefix="multiturnlens-aichat-") as directory:
        (Path(directory) / "config.yaml").write_text(
            json.dumps(profile, ensure_ascii=False)
        )
        env = {
            "PATH": os.defpath,
            "HOME": directory,
            "AICHAT_CONFIG_DIR": directory,
            "UPSTREAM_API_KEY": token or "",
            "LANG": "en_US.UTF-8",
        }
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            addr = f"127.0.0.1:{sock.getsockname()[1]}"
        proc = subprocess.Popen(
            [binary(), "--serve", addr],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            with httpx.Client(
                base_url="http://" + addr, trust_env=False, timeout=120
            ) as client:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        raise ValueError("AIChat 启动失败，请核对模型 ID 和服务地址")
                    try:
                        installed = (
                            client.get("/v1/models", timeout=0.5).json().get("data", [])
                        )
                        if any(m.get("id") == payload["model"] for m in installed):
                            break
                    except (httpx.HTTPError, ValueError):
                        pass
                    time.sleep(0.05)
                else:
                    raise ValueError("AIChat 未在规定时间内就绪")
                entry = None
                if connection.project_key:
                    rates = prices(model, "api")
                    bound = len(dump(payload).encode()) + 128 * len(messages) + 1024
                    amount = (bound * rates[0] + MAX_OUTPUT * rates[2]) / 1e6
                    entry = reserve(
                        run, "agent", model, budget or cap(), amount, payload, False
                    )
                try:
                    response = client.post("/v1/chat/completions", json=payload)
                    response.raise_for_status()
                    data = response.json()
                    answer = data["choices"][0]["message"]["content"]
                    if not isinstance(answer, str) or not answer.strip():
                        raise ValueError("模型没有返回回复正文")
                    if entry is not None:
                        usage = data.get("usage") or {}
                        cost = (
                            charge_for(usage, rates)
                            if usage.get("total_tokens", 0) > 0
                            else None
                        )
                        if cost is not None:
                            with db() as c:
                                c.execute(
                                    "UPDATE ledger SET status='returned',cost=?,usage=? WHERE id=?",
                                    (cost, dump(usage), entry),
                                )
                    return answer, data.get("model"), payload
                except (
                    httpx.HTTPError,
                    ValueError,
                    KeyError,
                    IndexError,
                    TypeError,
                ) as exc:
                    raise ValueError(
                        "AIChat 调用所选模型失败，请核对服务地址、模型 ID、密钥及供应商额度。"
                    ) from exc
                finally:
                    if entry is not None:
                        with db() as c:
                            c.execute(
                                "UPDATE ledger SET status='uncertain' WHERE id=? AND status='reserved'",
                                (entry,),
                            )
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
