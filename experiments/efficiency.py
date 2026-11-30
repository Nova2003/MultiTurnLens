"""E5. Equal token ceilings for four discovery policies on a frozen held-out queue."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch
from uuid import uuid4

import httpx
from adapters import model, travel
from multiturnlens_core import engine, fault
from multiturnlens_core.intent import Scenario
from multiturnlens_core.storage import ROOT, db, init

TOKEN_CAP = 6000
GROUPS = ("fixed", "free", "dynamic", "dynamic_fault")
ENDPOINT = "http://127.0.0.1:8099/v1"


class TokenStop(Exception):
    """No completion was submitted for this request."""


def fingerprint(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


class Allowance:
    def __init__(self, group, run, cap):
        self.group, self.run, self.cap = group, run, cap
        self.used = 0
        self.calls = []
        self.blocked = None

    def execute(self, role, messages, settings, run, mode):
        if mode != "local" or model.config(role, mode)[0] != ENDPOINT:
            raise ValueError("E5 only runs on the designated loopback llama.cpp endpoint")
        with httpx.Client(base_url=ENDPOINT.removesuffix("/v1"), trust_env=False, timeout=30) as client:
            rendered = client.post("/apply-template", json={"messages":messages}).raise_for_status().json()["prompt"]
            ids = client.post("/tokenize", json={"content":rendered, "add_special":True,
                                                 "parse_special":True}).raise_for_status().json()["tokens"]
        # Upper bound for this pinned server. Compare every preflight prediction with reported usage.
        reserved = len(ids) + 16 + settings["max_output"]
        if self.used + reserved > self.cap:
            self.blocked = {"role":role, "used":self.used, "proposed_reserve":reserved, "remaining":self.cap-self.used}
            raise TokenStop
        raw = model.call(role, messages, settings, self.run, mode)
        with db() as conn:
            entry = dict(conn.execute("SELECT * FROM ledger WHERE run=? ORDER BY id DESC LIMIT 1",
                                      (self.run,)).fetchone())
        for key in ("request","response","usage"):
            entry[key] = json.loads(entry[key])
        usage = entry["usage"]
        actual = usage["prompt_tokens"] + usage["completion_tokens"]
        if actual > reserved or usage["prompt_tokens"] > len(ids) + 16:
            raise RuntimeError("Server token counter mismatch. Stop before another request.")
        self.used += actual
        self.calls.append({**entry,"token_reservation":reserved,"rendered_prompt_tokens":len(ids),
                           "cumulative_tokens":self.used})
        return raw


def test_path(case, config, allowance, label):
    trace = {"id":case.id,"label":label,"scenario":case.model_dump(),"turns":[],"status":"completed"}
    for i in range(len(case.turns)):
        try:
            turn = engine.evaluate_turn(case,i,trace["turns"],config,allowance.run)
        except TokenStop:
            trace["status"] = "budget_stopped"
            break
        trace["turns"].append(turn)
    return trace


def signals(trace):
    # A tainted prefix prevents attribution to the agent until a human reviews the simulator.
    found = []
    for t in trace["turns"]:
        if t["audit"]["status"] != "valid":
            break
        if t["decision"]["verdict"] != "fail":
            continue
        output = t["output"]
        if output["action"] is None:
            issues = [("结构化动作缺失","action")]
        else:
            issues = [(e["code"],e["key"]) for e in t["rule"]["violations"]]
        for code, key in issues:
            found.append({"signature":[code,key],"case":trace["id"],"turn":t["n"],"path":trace["label"],
                          "actual":output["raw"],"rule":t["rule"],"user":t["user"]})
    return found


def execute(group, cases, cap, ident):
    allowance = Allowance(group, f"e5-{ident}-{group}",cap)
    config = {**engine.DEFAULT, "agent":"T0", "mode":"local", "sim":"S1" if group=="free" else "S0",
              "judge":"rule", "retries":0, "seed":41, "max_output":180}
    paths, evidence = [], {}
    def record(path):
        paths.append(path)
        for row in signals(path):
            sig = tuple(row["signature"])
            evidence.setdefault(sig,[]).append(row)

    # Both module references delegate to the unmodified, recorded inference transport.
    with ExitStack() as guards:
        for module in (engine,travel):
            guards.enter_context(patch.object(module,"call",allowance.execute))
        for case in cases:
            full, _ = fault.controls(case)
            chosen = full if group == "fixed" else case
            path = test_path(chosen,config,allowance,"single" if group == "fixed" else "original")
            record(path)
            if allowance.blocked:
                break
            if group == "dynamic_fault" and signals(path):
                # Pre-declared one-shot terminal-equivalent control; use the same model and allowance.
                control = test_path(full,config,allowance,"terminal_control")
                record(control)
                if allowance.blocked:
                    break
    counts = {"group":group, "token_cap":cap,"tokens":allowance.used,"calls":len(allowance.calls),
              "finished":sum(p["status"]=="completed" for p in paths),
              "finished_originals":sum(p["status"]=="completed" and p["label"]!="terminal_control" for p in paths),
              "completed_controls":sum(p["status"]=="completed" and p["label"]=="terminal_control" for p in paths),
              "review_or_invalid_paths":sum(any(t["audit"]["status"]!="valid" for t in p["turns"]) for p in paths),
              "unique_candidate_signatures":len(evidence),"human_confirmed_distinct_bugs":None,
              "stop":"token_ceiling" if allowance.blocked else "queue_exhausted","blocked_request":allowance.blocked}
    return counts, {"group":group, "config":config, "run":allowance.run,"paths":paths,
                    "candidates":[{"signature":list(k),"occurrences":v,"independent_label":None} for k,v in evidence.items()],
                    "calls":allowance.calls}


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--output", type=Path)
    output=ap.parse_args().output or Path(mkdtemp(prefix="multiturnlens-e5-"))
    output.mkdir(parents=True,exist_ok=True)
    if any(output.iterdir()):
        raise SystemExit("请使用空目录保存本次试验，避免覆盖已有证据。")
    os.environ.update({"MULTITURNLENS_DB":str(ROOT/"runtime"/"efficiency.sqlite"),
                       "LOCAL_BASE_URL":ENDPOINT,"LOCAL_AGENT_MODEL":"qwen-local","LOCAL_SIMULATOR_MODEL":"qwen-local"})
    init()
    ds=ROOT/"datasets/travel-v1.json"
    queue=[Scenario.model_validate(item) for item in json.loads(ds.read_bytes()) if item["family"]=="revision"]
    assert all(case.split=="test" and len(fault.controls(case))==2 for case in queue)
    # Identical workload for all groups. Repeat cycling the queue until the cap to avoid idle fixed baseline.
    # Replays of a scenario cannot create extra signatures by repetition.
    cases=queue*12
    model_path=ROOT/"runtime/inference/travel.gguf"
    ident=uuid4().hex
    started=datetime.now(timezone.utc).isoformat()
    files=[ROOT/p for p in ("experiments/efficiency.py","adapters/model.py","adapters/travel.py","multiturnlens_core/engine.py",
                            "multiturnlens_core/fault.py","multiturnlens_core/intent.py","multiturnlens_core/audit.py")]
    protocol={"token_cap":TOKEN_CAP,"qwen_gguf_sha256":fingerprint(model_path),"dataset_sha256":fingerprint(ds),
              "source_sha256":{str(p.relative_to(ROOT)):fingerprint(p) for p in files},
              "queue":[c.id for c in queue],"cycles_limit":12,"fixed_order":GROUPS,"started_utc":started}
    (output/"protocol.json").write_text(json.dumps(protocol,ensure_ascii=False,indent=2)+"\n")
    summary=[]
    for group in GROUPS:
        counts,raw=execute(group,cases,TOKEN_CAP,ident)
        summary.append(counts)
        (output/(group+".json")).write_text(json.dumps(raw,ensure_ascii=False,indent=1)+"\n")
        print(group,counts,flush=True)
    (output/"summary.json").write_text(json.dumps({"groups":summary,"finished_utc":datetime.now(timezone.utc).isoformat()},
                                                  ensure_ascii=False,indent=2)+"\n")
    print(output)


if __name__=="__main__":
    main()
