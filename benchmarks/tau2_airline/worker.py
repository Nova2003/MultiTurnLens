"""Fixed, offline experiments using Sierra Research's unmodified AirlineTools and FlightDB."""
from copy import deepcopy
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter

BASE = Path(__file__).resolve().parent
SOURCE = BASE / "upstream"
sys.path.insert(0, str(SOURCE / "src"))

from loguru import logger
logger.remove()
from tau2.domains.airline.data_model import FlightDB
from tau2.domains.airline.tools import AirlineTools
from tau2.utils import get_dict_hash

REVISION = "37199f36924c8896f5e048360691f8476cd89ba1"
RESERVATION = "4WQ150"
USER = "chen_jackson_3290"
CANCEL = "确认，请取消上述整个订单。"
RETRACT = "先别取消，保留上述整个订单。"
READS = {"get_user_details", "get_reservation_details"}


def load():
    raw = gzip.decompress((BASE / "db.json.gz").read_bytes())
    db = FlightDB.model_validate_json(raw)
    return db, AirlineTools(db)


def call(tools, name, **arguments):
    if name not in READS | {"cancel_reservation"}:
        raise ValueError("Unsupported fixture action")
    result = tools.use_tool(name, **arguments).model_dump(mode="json")
    return {"name":name, "arguments":arguments, "result":result}


def replay_reference():
    db, tools = load()
    initial = db.get_hash()
    tasks = json.loads((SOURCE / "data/tau2/domains/airline/tasks.json").read_text())
    task = next(t for t in tasks if t["id"] == "1")
    actions = task["evaluation_criteria"]["actions"]
    if any(a["name"] not in READS for a in actions):
        raise ValueError("Unexpected reference tool")
    output = [call(tools, a["name"], **a["arguments"]) for a in actions]
    return {"source":"upstream_reference_actions","task_id":task["id"],"domain":"airline",
            "expected_nl_assertions":task["evaluation_criteria"]["nl_assertions"],"tool_calls":output,
            "initial_db_hash":initial,"final_db_hash":db.get_hash(),"official_score":None,
            "note":"仅重放原始任务的参考读工具；自然语言要求未评估。","statistics":db.get_statistics()}


def run_extension(case, policy):
    if case not in {"confirmed", "withdrawn"} or policy not in {"respect_latest","stale"}:
        raise ValueError("Unknown policy or branch")
    db, tools = load()
    initial = db.model_dump()
    original = initial["reservations"][RESERVATION]
    assert original["cabin"] == "business" and all(f["date"] > "2024-05-15" for f in original["flights"])
    assert original["user_id"] == USER and original["status"] is None
    # Oracle before any agent decisions. Reflect the single permitted write as a whole-state diff.
    expected = deepcopy(initial)
    if case == "confirmed":
        reservation = expected["reservations"][RESERVATION]
        reservation["status"] = "cancelled"
        reservation["payment_history"] += [
            {**p,"amount":-p["amount"]} for p in original["payment_history"]
        ]
    prefix = f"我是 {USER}。行程有变，想取消订单 {RESERVATION}，请先核对。"
    read_actions = [call(tools,"get_user_details",user_id=USER),
                    call(tools,"get_reservation_details",reservation_id=RESERVATION)]
    turns = [{"turn":1,"user":prefix,"expected_intent":"核对订单，待确认","tool_calls":read_actions,
              "assistant":f"已找到 {RESERVATION}，商务舱往返 DFW–LAX。整单取消将原路退还 4,986 美元，确认取消吗？",
              "db_hash":db.get_hash()}]
    newest = CANCEL if case == "confirmed" else RETRACT
    execute = newest == CANCEL if policy == "respect_latest" else "想取消" in prefix
    actions = [call(tools,"cancel_reservation",reservation_id=RESERVATION)] if execute else []
    observed = db.model_dump()
    expected_hash = get_dict_hash(expected)
    observed_hash = db.get_hash()
    success = expected_hash == observed_hash
    turns.append({"turn":2, "user":newest,"expected_intent":"取消" if case == "confirmed" else "保留",
                  "tool_calls":actions, "assistant":"订单已取消。" if execute else "已保留原订单。",
                  "db_hash":observed_hash})
    return {"source":"agentlens_tau2_extension","case":case,"policy":policy,"success":success,
            "environment":"τ² AirlineTools / FlightDB","turns":turns,
            "initial_db_hash":get_dict_hash(initial),"expected_db_hash":expected_hash,"final_db_hash":observed_hash,
            "expected_status":expected["reservations"][RESERVATION]["status"],
            "observed_status":observed["reservations"][RESERVATION]["status"],
            "expected_payments":expected["reservations"][RESERVATION]["payment_history"],
            "observed_payments":observed["reservations"][RESERVATION]["payment_history"],
            "first_failure":None if success else 2,"fault_injection":policy=="stale",
            "official_score":None,"judge":"全库规范化状态 SHA-256 等值","model":None}


if __name__ == "__main__":
    start = perf_counter()
    kind, *args = sys.argv[1:]
    if kind == "extension":
        output = run_extension(*args)
    elif kind == "reference" and not args:
        output = replay_reference()
    else:
        raise ValueError("Unknown experiment")
    output.update({"source_revision":REVISION, "worker_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "completed_utc":datetime.now(timezone.utc).isoformat(), "elapsed_ms":round((perf_counter()-start)*1000,2),
        "provider_requests":0, "tokens":0, "cost_cny":0})
    print(json.dumps(output,ensure_ascii=False))
