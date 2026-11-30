import json
import queue
import threading
import uuid
from datetime import datetime, timezone

from adapters.model import BudgetStop
from adapters.querychat import MODEL as QUERYCHAT_LOCAL_MODEL
from multiturnlens_core.engine import evaluate_turn, outcome
from multiturnlens_core.intent import Scenario
from multiturnlens_core.storage import ROOT, db, dump, init

from multiturnlens_core import workspaces

pending = queue.Queue()
shutdown = threading.Event()
worker = None


def now():
    return datetime.now(timezone.utc).isoformat()


def uid():
    return uuid.uuid4().hex[:12]


def start():
    global worker
    if workspaces.origin():
        for path in workspaces.root().glob("*/ready"):
            token = workspaces.current.set(path.parent)
            try:
                pause_interrupted()
            finally:
                workspaces.current.reset(token)
    else:
        init()
        pause_interrupted()
    shutdown.clear()
    worker = threading.Thread(target=loop, daemon=True)
    worker.start()


def pause_interrupted():
    with db() as c:
        c.execute(
            "UPDATE runs SET status='paused',error='服务重启，已保存完整轮次。请手动继续。' WHERE status IN ('running','queued')"
        )


def stop():
    shutdown.set()
    pending.put(None)
    if worker:
        worker.join(timeout=2)


def enqueue(project, settings, cases, *, transcripts=None):
    run = uid()
    with db() as c:
        if workspaces.origin():
            c.execute("BEGIN IMMEDIATE")
            active = c.execute("SELECT count(*) FROM runs WHERE status IN ('running','queued')").fetchone()[0]
            if active >= 3:
                raise ValueError("当前工作区有三批测试正在进行，请等一批结束后再开始。")
        c.execute(
            "INSERT INTO runs(id,project,config,cases,status,created) VALUES (?,?,?,?,?,?)",
            (run, project, dump(settings), dump(cases), "queued", now()),
        )
        if transcripts is not None:
            c.execute("INSERT INTO annotations VALUES (?,?)", ("transcripts:" + run, dump(transcripts)))
    wake()
    return run


def wake():
    pending.put(workspaces.current.get())


def loop():
    while not shutdown.is_set():
        folder = pending.get()
        if shutdown.is_set():
            return
        if workspaces.origin() and folder is None:
            continue
        token = workspaces.current.set(folder)
        try:
            run_next()
        finally:
            workspaces.current.reset(token)


def run_next():
    with db() as c:
        row = c.execute(
            "SELECT id FROM runs WHERE status='queued' ORDER BY created LIMIT 1"
        ).fetchone()
        if row:
            c.execute(
                "UPDATE runs SET status='running' WHERE id=? AND status='queued'",
                (row[0],),
            )
    if row:
        run = row[0]
        try:
            execute(run)
        except Exception as e:
            message = (
                str(e)[:400] if isinstance(e, ValueError) else type(e).__name__
            )
            with db() as c:
                c.execute(
                    "UPDATE runs SET status=?,error=? WHERE id=? AND status='running'",
                    (
                        "budget_stop" if isinstance(e, BudgetStop) else "error",
                        message,
                        run,
                    ),
                )



def execute(run):
    from contextlib import nullcontext
    from functools import partial

    from adapters.querychat import model_session
    from adapters.querychat import reply as querychat_reply

    with db() as c:
        r = c.execute("SELECT * FROM runs WHERE id=?", (run,)).fetchone()
    settings = json.loads(r["config"])
    remote = (
        settings.get("querychat_model", QUERYCHAT_LOCAL_MODEL) != QUERYCHAT_LOCAL_MODEL
    )
    session = nullcontext()
    if settings["mode"] == "querychat":
        session = (
            nullcontext(partial(querychat_reply, None, run=run))
            if remote
            else model_session()
        )
    with session as reply:
        execute_cases(run, settings, json.loads(r["cases"]), reply)


def execute_cases(run, settings, cases, reply):
    transcripts = None
    if settings["mode"] == "import":
        with db() as c:
            saved = c.execute("SELECT body FROM annotations WHERE id=?", ("transcripts:" + run,)).fetchone()
        if not saved:
            raise ValueError("未找到此批次的原始历史对话")
        transcripts = json.loads(saved["body"])
    for idx, body in enumerate(cases):
        case = Scenario.model_validate(body)
        with db() as c:
            cached = c.execute(
                "SELECT body FROM traces WHERE run=? AND idx=?", (run, idx)
            ).fetchone()
        trace = json.loads(cached[0]) if cached else {"scenario": body, "turns": []}
        for i in range(
            len(trace["turns"]), min(len(case.turns), settings["max_turns"])
        ):
            with db() as c:
                status = c.execute(
                    "SELECT status FROM runs WHERE id=?", (run,)
                ).fetchone()[0]
            if shutdown.is_set() or status != "running":
                return
            turn = evaluate_turn(
                case, i, trace["turns"], settings, run,
                imported=transcripts[idx][i] if transcripts is not None else None, querychat_reply=reply
            )
            trace["turns"].append(turn)
            trace["result"] = outcome(trace)
            with db() as c:
                c.execute(
                    "INSERT OR REPLACE INTO traces VALUES (?,?,?)",
                    (run, idx, dump(trace)),
                )
                if (
                    reply is not None
                    and settings.get("querychat_model", QUERYCHAT_LOCAL_MODEL)
                    == QUERYCHAT_LOCAL_MODEL
                ):
                    from adapters.querychat import record_usage

                    record_usage(c, run, idx, turn)
    with db() as c:
        c.execute(
            "UPDATE runs SET status='done' WHERE id=? AND status='running'", (run,)
        )


def seed():
    # Replay stored measurements into the product; never invent rows for the overview.
    for mode in ("mock", "local"):
        path = ROOT / "reports" / mode / "traces.jsonl"
        if not path.exists() or not (path.parent / "summary.json").exists():
            continue
        records = [json.loads(line) for line in path.read_text().splitlines()]
        for v in ("T0", "T1", "T2"):
            data = [r for r in records if r["experiment"] == "E6" and r["arm"] == v]
            if not data:
                continue
            run = f"study-{mode}-{v}"
            with db() as c:
                if c.execute("SELECT 1 FROM runs WHERE id=?", (run,)).fetchone():
                    continue
                c.execute(
                    "INSERT INTO runs(id,project,config,cases,status,created) VALUES (?,?,?,?,?,?)",
                    (
                        run,
                        "travel",
                        dump({**data[0]["config"], "study": "E6"}),
                        dump([r["trace"]["scenario"] for r in data]),
                        "done",
                        json.loads((path.parent / "summary.json").read_text())[
                            "completed_utc"
                        ],
                    ),
                )
                for idx, row in enumerate(data):
                    c.execute(
                        "INSERT INTO traces VALUES (?,?,?)",
                        (run, idx, dump(row["trace"])),
                    )
                    for m in row["calls"]:
                        c.execute(
                            "INSERT INTO ledger(run,role,model,reservation,cost,usage,request,response,status) VALUES (?,?,?,?,?,?,?,?,?)",
                            (
                                run,
                                m["role"],
                                m["model"],
                                m["reservation"],
                                m["cost"],
                                dump(m["usage"]),
                                dump(m["request"]),
                                dump(m["response"]),
                                m["status"],
                            ),
                        )
