"""Reproduce E1/E6 and FaultLens traces without any paid endpoint."""

import argparse
import hashlib
import json
import platform
import statistics
from datetime import datetime, timezone
from pathlib import Path
from multiturnlens_core.engine import DEFAULT, aggregate, run_sync
from multiturnlens_core.fault import controls, minimize
from multiturnlens_core.storage import ROOT, db, dump, init
from datasets.generate import build


def fingerprint():
    files = sorted(
        p
        for d in ("adapters", "multiturnlens_core", "datasets", "experiments")
        for p in (ROOT / d).glob("*.py")
    )
    return {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in files
    }


def experiment(mode, output):
    init()
    dest = ROOT / "reports" / output
    if dest.exists() and any(dest.iterdir()):
        raise ValueError("请指定新的 --output 路径以保留已执行实验")
    dest.mkdir(parents=True, exist_ok=True)
    start = datetime.now(timezone.utc).isoformat()
    group_id = "exp-" + start
    configs = []
    cases = build()
    if mode == "mock":
        e1 = [s for s in cases if s.split == "test" and controls(s)]
        e6 = [s for s in cases if s.split == "test"]
    else:
        e1 = [s for s in cases if s.id in ("revision-01", "revision-02")]
        e6 = [s for s in cases if s.id in ("revision-01", "resume-01", "group-01")]
    for s in e1:
        for arm, c in zip(("完整", "分片", "修改"), [*controls(s), s]):
            for repeat in range(2 if mode == "local" and s == e1[0] else 1):
                configs.append(("E1", arm, c, "T0", repeat))
    for s in e6:
        for v in ("T0", "T1", "T2"):
            configs.append(("E6", v, s, v, 0))
    rows = []
    with (dest / "traces.jsonl").open("w") as stream:
        for n, (exp, arm, s, v, rep) in enumerate(configs):
            run = f"{group_id}-{n}"
            conf = {**DEFAULT, "agent": v, "mode": mode, "seed": 41 + rep}
            trace = run_sync(s, conf, run)
            with db() as c:
                calls = [
                    dict(x)
                    for x in c.execute(
                        "SELECT role,model,request,response,usage,reservation,cost,status FROM ledger WHERE run=? ORDER BY id",
                        (run,),
                    )
                ]
            for call in calls:
                for key in ("request", "response", "usage"):
                    call[key] = json.loads(call[key]) if call[key] else None
            row = {
                "experiment": exp,
                "arm": arm,
                "repeat": rep,
                "config": conf,
                "run": run,
                "calls": calls,
                "trace": trace,
            }
            stream.write(dump(row) + "\n")
            stream.flush()
            rows.append(row)
    groups = {}
    for exp, arm, *_ in configs:
        selected = [r for r in rows if (r["experiment"], r["arm"]) == (exp, arm)]
        traces = [r["trace"] for r in selected]
        calls = [c for r in selected for c in r["calls"]]
        latency = [t["latency_ms"] for tr in traces for t in tr["turns"]]
        groups[exp + " / " + arm] = {
            **aggregate(traces),
            "tokens": sum((c["usage"] or {}).get("total_tokens", 0) for c in calls),
            "median_turn_ms": statistics.median(latency),
            "observed_model_calls": len(calls),
        }
    result = {
        "mode": mode,
        "started_utc": start,
        "completed_utc": datetime.now(timezone.utc).isoformat(),
        "python": platform.python_version(),
        "dataset": "travel-v1",
        "dataset_sha256": hashlib.sha256(
            (ROOT / "datasets/travel-v1.json").read_bytes()
        ).hexdigest(),
        "code_sha256": fingerprint(),
        "groups": groups,
        "n": len(rows),
        "api_fee_cny": 0,
        "model_artifact": "Qwen2.5-0.5B-Instruct-GGUF Q4_K_M SHA256 74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
        if mode == "local"
        else None,
    }
    if mode == "mock":
        sample = next(s for s in cases if s.id == "revision-01")
        result["faultlens"] = minimize(sample, DEFAULT)
    (dest / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(
        mode,
        result["n"],
        {k: (v["pass"], v["valid"]) for k, v in groups.items()},
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mode", choices=["mock", "local"], default="mock")
    p.add_argument("--output", default=None)
    a = p.parse_args()
    experiment(
        a.mode,
        a.output
        or (
            "replay-"
            + a.mode
            + "-"
            + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        ),
    )
