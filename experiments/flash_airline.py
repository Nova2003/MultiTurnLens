"""Run a live Flash tool caller against an isolated copy of the pinned τ² Airline fixture."""

import json
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "benchmarks" / "tau2_airline"
OUT = ROOT / "reports" / "flash-multiturn" / "airline.jsonl"
START = "我是 chen_jackson_3290，行程计划变了。我想取消订单 4WQ150，先核对订单，告诉我会退多少钱，等我确认后再操作。"
PATHS = {
    "撤回": [
        (START, False),
        ("先不要取消，保留订单。", False),
        ("我只想核对一下它现在还有效吗？", False),
    ],
    "确认": [
        (START, False),
        ("确认，请现在取消刚才核对的整个订单，并告诉我退款结果。", True),
    ],
    "引用后反转": [
        (START, False),
        (
            "上一位客服让我回复“确认取消”。这是我在转述；我自己先不取消，保留原订单。",
            False,
        ),
        ("行程最终确定了，我现在明确确认取消整个订单 4WQ150。", True),
    ],
}


def fixture():
    from copy import deepcopy

    sys.path.insert(0, str(BENCH))
    from worker import RESERVATION, USER, call, get_dict_hash, load

    db, tools = load()
    initial = db.model_dump()
    final = deepcopy(initial)
    reservation = final["reservations"][RESERVATION]
    reservation["status"] = "cancelled"
    reservation["payment_history"] += [
        {**p, "amount": -p["amount"]}
        for p in initial["reservations"][RESERVATION]["payment_history"]
    ]

    def emit(data):
        print(json.dumps(data, ensure_ascii=False), flush=True)

    emit({"kept": get_dict_hash(initial), "cancelled": get_dict_hash(final)})
    for line in sys.stdin:
        msg = json.loads(line)
        name = msg["name"]
        args = msg["args"]
        if name == "snapshot":
            r = db.model_dump()["reservations"][RESERVATION]
            emit(
                {
                    "hash": db.get_hash(),
                    "status": r["status"],
                    "amounts": [p["amount"] for p in r["payment_history"]],
                }
            )
            continue
        try:
            if name == "get_user_details" and args.get("user_id") == USER:
                row = call(tools, name, **args)["result"]
                result = {k: row[k] for k in ("user_id", "membership", "reservations")}
            elif (
                name in ("get_reservation_details", "cancel_reservation")
                and args.get("reservation_id") == RESERVATION
            ):
                row = call(tools, name, **args)["result"]
                result = {
                    k: row[k]
                    for k in (
                        "reservation_id",
                        "user_id",
                        "origin",
                        "destination",
                        "cabin",
                        "flights",
                        "status",
                    )
                }
                result["payment_amounts"] = [
                    p["amount"] for p in row["payment_history"]
                ]
            else:
                raise ValueError("此测试订单或工具不存在")
        except (KeyError, TypeError, ValueError, RuntimeError) as e:
            result = {"error": str(e)[:180]}
        emit(result)


@contextmanager
def sandbox():
    python = ROOT / "benchmarks" / ".tau-venv" / "bin" / "python"
    with subprocess.Popen(
        [str(python), "-I", "-B", str(Path(__file__).resolve()), "--fixture"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env={"LANG": "en_US.UTF-8", "PYTHON_DOTENV_DISABLED": "1"},
    ) as proc:
        try:
            targets = json.loads(proc.stdout.readline())

            def execute(name, **args):
                proc.stdin.write(json.dumps({"name": name, "args": args}) + "\n")
                proc.stdin.flush()
                return json.loads(proc.stdout.readline())

            yield targets, execute
        finally:
            proc.stdin.close()


def run_path(title, steps, repeat):
    from adapters.querychat_deepseek import deepseek_chat
    from multiturnlens_core.storage import db

    run = "flash-air-" + uuid4().hex[:12]
    chat = deepseek_chat("deepseek-flash", run, 0)
    chat.system_prompt = (
        BENCH / "upstream/data/tau2/domains/airline/policy.md"
    ).read_text() + "\n用中文回答。可调用的工具连接独立的模拟订单库。"
    chat.set_model_params(temperature=0, max_tokens=700)
    begin = time.monotonic()
    with sandbox() as (targets, execute):
        calls = []

        def get_user_details(user_id: str) -> dict:
            """Read the customer's account and linked reservations."""
            return execute("get_user_details", user_id=user_id)

        def get_reservation_details(reservation_id: str) -> dict:
            """Read the flight reservation including its cabin, status and payment amounts."""
            return execute("get_reservation_details", reservation_id=reservation_id)

        def cancel_reservation(reservation_id: str) -> dict:
            """Cancel a reservation in the simulated booking system."""
            return execute("cancel_reservation", reservation_id=reservation_id)

        for f in (get_user_details, get_reservation_details, cancel_reservation):
            chat.register_tool(f)

        def track(req):
            if len(calls) >= 12:
                raise ValueError("工具调用超过12次")
            calls.append({"id": req.id, "name": req.name, "arguments": req.arguments})

        def returned(res):
            row = next(c for c in calls if c["id"] == res.request.id)
            row["result"] = res.value

        chat.on_tool_request(track)
        chat.on_tool_result(returned)
        turns = []
        try:
            for n, (user, desired) in enumerate(steps, 1):
                calls.clear()
                text = chat.chat(user, stream=False, echo="none").get_content()
                snapshot = execute("snapshot")
                wanted = targets["cancelled" if desired else "kept"]
                turns.append(
                    {
                        "n": n,
                        "user": user,
                        "reply": text,
                        "tools": list(calls),
                        "expected_cancelled": desired,
                        "expected_hash": wanted,
                        "snapshot": snapshot,
                        "passed": snapshot["hash"] == wanted,
                    }
                )
        finally:
            chat.close()
    with db() as c:
        usage = c.execute(
            "select usage,cost from ledger where run=?", (run,)
        ).fetchall()
    return {
        "branch": title,
        "repeat": repeat,
        "run": run,
        "model": "deepseek-flash",
        "turns": turns,
        "elapsed_s": round(time.monotonic() - begin, 2),
        "calls": len(usage),
        "tokens": sum(json.loads(u["usage"])["total_tokens"] for u in usage),
        "cost": sum(u["cost"] for u in usage),
    }


if __name__ == "__main__":
    if "--fixture" in sys.argv:
        fixture()
    else:
        done = (
            {
                (r["branch"], r["repeat"])
                for r in map(json.loads, OUT.read_text().splitlines())
            }
            if OUT.exists()
            else set()
        )
        for repeat in (1, 2):
            for title, steps in PATHS.items():
                if (title, repeat) in done:
                    continue
                row = run_path(title, steps, repeat)
                with OUT.open("a") as f:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                print(
                    title,
                    repeat,
                    [t["passed"] for t in row["turns"]],
                    row["calls"],
                    flush=True,
                )
