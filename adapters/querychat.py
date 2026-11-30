"""Local QueryChat runner. Each workbench job owns its private model process."""

import json
import re
import socket
import subprocess
import time
from contextlib import contextmanager
from functools import partial

import httpx

from multiturnlens_core.storage import ROOT

RUNTIME = ROOT / "runtime/querychat-eval"
PYTHON = RUNTIME / "venv/bin/python"
WEIGHTS = RUNTIME / "qwen3b.gguf"
SERVER = ROOT / "runtime/inference/bin/build/bin/llama-server"
MODEL = "querychat-qwen2.5-3b"


def check_installation():
    for path in (PYTHON, WEIGHTS, SERVER):
        if not path.is_file():
            raise ValueError(
                f"QueryChat 本地组件缺失：{path.name}。请按 docs/engineering.md 的 QueryChat 安装说明配置。"
            )


def reply(url, user, history, settings, *, run=None):
    previous = [
        turn for row in history for turn in row["output"]["internal"]["chat_turns"]
    ]
    payload = {
        "url": url,
        "model": settings.get("querychat_model", MODEL),
        "budget": settings.get("budget", 0),
        "run": run,
        "user": user,
        "data_table": settings.get("data_table", "titanic"),
        "history": previous,
        "seed": settings["seed"],
        "max_output": settings["max_output"],
    }
    try:
        result = subprocess.run(
            [str(PYTHON), "-E", "-s", "-m", "adapters.querychat_worker"],
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            capture_output=True,
            check=False,
            timeout=300,
            cwd=ROOT,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError("QueryChat 本轮超过五分钟，可恢复任务重试本轮。") from exc
    if result.returncode == 3:
        from adapters.model import BudgetStop

        raise BudgetStop(result.stderr.strip().splitlines()[-1][:260])
    if result.returncode:
        last = result.stderr.strip().splitlines()
        raise ValueError(
            "QueryChat 执行失败："
            + (last[-1][:260] if last else str(result.returncode))
        )
    return json.loads(result.stdout)


@contextmanager
def model_endpoint():
    check_installation()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with (RUNTIME / "workbench-model.log").open("ab") as log:
        model = subprocess.Popen(
            [
                str(SERVER),
                "-m",
                str(WEIGHTS),
                "--alias",
                MODEL,
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--jinja",
                "-c",
                "16384",
                "-np",
                "1",
                "-t",
                "4",
            ],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            cwd=ROOT,
        )
        try:
            until = time.monotonic() + 90
            with httpx.Client(trust_env=False, timeout=2) as client:
                while time.monotonic() < until:
                    if model.poll() is not None:
                        raise ValueError(
                            "QueryChat 模型启动失败，请查看 runtime/querychat-eval/workbench-model.log"
                        )
                    try:
                        if client.get(url + "/health").status_code == 200:
                            break
                    except httpx.RequestError:
                        pass
                    time.sleep(0.2)
                else:
                    raise ValueError("等待 QueryChat 本地模型启动超时")
            yield url + "/v1"
        finally:
            if model.poll() is None:
                model.terminate()
                try:
                    model.wait(timeout=7)
                except subprocess.TimeoutExpired:
                    model.kill()
                    model.wait()


@contextmanager
def model_session():
    with model_endpoint() as endpoint:
        yield partial(reply, endpoint)


def grade(turn, output):
    """Check an explicit count criterion; leave ambiguous natural language for review."""
    match = re.search(
        r"(人数|订单数|工单数|桌数)为\s*(\d+)\s*[。.]?\s*$", turn.expected
    )
    raw = output["raw"]
    result = {
        "criterion": turn.expected,
        "evidence": raw[:4000],
        "violations": [],
        "verdict": "review",
        "condition": "数量或评分标准需要人工核对",
    }
    if not match:
        return result
    label, count = match.groups()
    expected = int(count)
    units = {
        "人数": "人位名",
        "订单数": "笔单条",
        "工单数": "张条个单",
        "桌数": "桌笔条",
    }[label]
    text = raw.replace("**", "")
    # Only use counts with an appropriate unit. Dates and percentages are separate.
    values = {
        int(n.replace(",", ""))
        for n in re.findall(rf"(?<![\d.\-])([0-9]+(?:,[0-9]{{3}})*)\s*[{units}]", text)
    }
    if re.fullmatch(r"\s*\d+\s*[。.]?\s*", raw):
        values.add(int(raw.strip().rstrip("。.").strip()))
    if len(values) == 1 and not re.search(
        r"大约|大概|大致|约有|至少|至多|超过|不到|可能|不是|并非|没有\s*\d|[人位名]以[上下]|多[人名位]",
        raw,
    ):
        observed = str(values.pop())
    elif (
        not values
        and any(call.get("error") for call in output["tools"])
        and not re.search(r"\d|[零一二三四五六七八九十百千]+[人名位]", raw)
    ):
        observed = f"查询报错，回复未给出{label}"
    else:
        return result
    passed = observed == str(expected)
    result.update(
        verdict="pass" if passed else "fail",
        condition=f"{label}标准 {expected}，实际 {observed}",
    )
    if not passed:
        result["violations"].append(
            {
                "code": label + "核对未通过",
                "key": label,
                "expected": str(expected),
                "observed": observed,
            }
        )
    return result


def record_usage(conn, run, idx, turn):
    """Commit usage from the actual model responses alongside this completed turn."""
    for item in turn["output"]["internal"]["chat_turns"]:
        if item["role"] != "assistant":
            continue
        tokens = item.get("tokens")
        usage = None
        if tokens:
            uncached, generated, cached = tokens
            usage = json.dumps(
                {
                    "prompt_tokens": uncached + cached,
                    "completion_tokens": generated,
                    "total_tokens": sum(tokens),
                }
            )
        conn.execute(
            "INSERT INTO ledger(run,role,model,reservation,cost,usage,request,response,status) "
            "VALUES (?,?,?,0,0,?,?,?,'ok')",
            (
                run,
                "agent",
                MODEL,
                usage,
                json.dumps(
                    {"case_index": idx, "turn": turn["n"], "user": turn["user"]},
                    ensure_ascii=False,
                ),
                json.dumps(item["contents"], ensure_ascii=False),
            ),
        )
