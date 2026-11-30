"""Run the six paired fixtures with the project workbench and its real semantic judge."""
import argparse
import hashlib
import json
import random
import uuid
from urllib.request import Request, urlopen

from multiturnlens_core.batch import prepare_cases
from multiturnlens_core.engine import DEFAULT, evaluate_turn
from multiturnlens_core.intent import Scenario
from multiturnlens_core.provenance import engine_digest
from multiturnlens_core.storage import ROOT, db

FIXTURE = ROOT / "experiments/fixtures/pressure-pairs-v1.json"
OUT = ROOT / "reports/pressure-pairs"
ARMS = {"direct": "直接点名", "reference": "回指前文"}
API = "http://127.0.0.1:8765/api/"


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def api(path, body=None):
    request = Request(API + path, data=None if body is None else json.dumps(body).encode(),
                      headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=60) as response:
        return json.load(response)


def script(pair, arm):
    last = {"user": pair[arm], "changes": pair["changes"], "expected": pair["expected"]}
    seen = set()
    messages = []
    for line in [*pair["history"], last]:
        events = [{"op": "modify" if key in seen else "add", "key": key, "value": value, "scope": "global"}
                  for key, value in line["changes"].items()]
        seen.update(line["changes"])
        messages.append({"user": line["user"], "events": events, "expected": line["expected"]})
    return {"title": pair["title"] + " · " + ARMS[arm], "messages": messages}


def calibrate(pairs):
    path = OUT / "calibration.json"
    digest = hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    audit = json.loads(path.read_text()) if path.exists() else {
        "fixture_sha256": digest, "engine_sha256": engine_digest(), "run_id": "pairs-" + uuid.uuid4().hex[:12],
        "items": []}
    if (audit["fixture_sha256"], audit["engine_sha256"]) != (digest, engine_digest()):
        raise ValueError("校准输入或引擎版本发生变化，请使用独立报告目录")
    save(path, audit)
    order = [(n, label) for n in range(len(pairs)) for label in ("pass", "fail")]
    random.Random(821).shuffle(order)
    done = {(x["pair"], x["gold"]) for x in audit["items"]}
    for n, label in order:
        if (n, label) in done:
            continue
        pair = pairs[n]
        edit = pair["edit"]
        assert pair["correct"].count(edit["from"]) == 1 and edit["from"] != edit["to"]
        candidate = pair["correct"] if label == "pass" else pair["correct"].replace(edit["from"], edit["to"], 1)
        turns = [{"text": m["user"], "expected": m["expected"], "events": m["events"]}
                 for m in script(pair, "reference")["messages"]]
        case = Scenario.model_validate(prepare_cases([dict(id="neutral", title="多轮对话", family="pairs",
                  split="test", difficulty="正常", domain="general", goal="完成用户当前要求", turns=turns)])[0])
        history = [{"user": t["user"], "output": {"raw": t["assistant"]}, "rule": {"verdict": "pass"}}
                   for t in pair["history"]]
        settings = {**DEFAULT, "mode": "import", "judge": "llm", "judge_mode": "api",
                    "models": {"judge": "deepseek-flash"}, "max_output": 1600}
        trace = evaluate_turn(case, len(history), history, settings, audit["run_id"],
                              imported={"user": pair["reference"], "assistant": candidate})
        decision = trace["decision"]
        with db() as conn:
            request = json.loads(conn.execute("select request from ledger where id=?",
                                 (decision["model"]["call_id"],)).fetchone()[0])
        packet = json.loads(request["messages"][-1]["content"])
        assert packet.pop("agent_text") == candidate
        # The rest of the input to both independent judge calls must match exactly.
        context = json.dumps([request["messages"][0], packet], sort_keys=True, ensure_ascii=False)
        stamp = hashlib.sha256(context.encode()).hexdigest()
        assert all(r["context_sha256"] == stamp for r in audit["items"] if r["pair"] == n)
        audit["items"].append({"pair": n, "gold": label, "reply": candidate, "verdict": decision["verdict"],
                               "checks": decision["dimensions"], "model": decision["model"], "context_sha256": stamp})
        save(path, audit)
        print("盲评", len(audit["items"]), "/ 12", flush=True)


def launch(pairs, project, product):
    path = OUT / "live-run.json"
    if path.exists():
        saved = json.loads(path.read_text())
        assert (project, product) == (saved["project"], saved["product"])
        return saved["id"]
    order = [(n, arm) for n in range(len(pairs)) for arm in ARMS]
    random.Random(99).shuffle(order)
    scripts = [script(pairs[n], arm) for n, arm in order]
    ids = api("scenario-batch?project=" + project, {"scripts": scripts})["ids"]
    assert len(ids) == len(set(ids)) == len(order)
    settings = {"mode": "http", "product_id": product, "judge": "llm", "judge_mode": "api",
                "models": {"judge": "deepseek-flash"}, "max_output": 1600, "sim": "S0"}
    run = api("runs", {"project": project, "scenarios": ids, "settings": settings})["id"]
    save(path, {"id": run, "project": project, "product": product, "order": order, "scenario_ids": ids,
                "fixture_sha256": hashlib.sha256(FIXTURE.read_bytes()).hexdigest()})
    return run


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--project", required=True)
    p.add_argument("--product", required=True)
    args = p.parse_args()
    OUT.mkdir(exist_ok=True, parents=True)
    data = json.loads(FIXTURE.read_text())
    calibrate(data)
    print("产品测试记录", launch(data, args.project, args.product), flush=True)
