"""Supplementary E2: agent and judge held fixed. Only the simulator uses the local LLM."""

import argparse
import json
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from multiturnlens_core.engine import run_sync, DEFAULT, aggregate
from multiturnlens_core.storage import ROOT, db, dump, init
from datasets.generate import build


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    dest = parser.parse_args().output
    if dest.exists() and any(dest.iterdir()):
        raise ValueError("请选择新的实验输出目录")
    dest.mkdir(parents=True, exist_ok=True)
    init()
    rows = []
    start = datetime.now(timezone.utc).isoformat()
    for sid in ("revision-01", "group-01", "resume-01"):
        scenario = next(s for s in build() if s.id == sid)
        for profile in ("S0", "S1", "S2"):
            run = "session-e2-" + start + "-" + sid + "-" + profile
            config = {
                **DEFAULT,
                "sim": profile,
                "sim_protocol": "session",
                "max_output": 120,
            }
            tr = run_sync(scenario, config, run)
            with db() as c:
                calls = [
                    dict(r)
                    for r in c.execute(
                        "SELECT role,model,request,response,usage FROM ledger WHERE run=? ORDER BY id",
                        (run,),
                    )
                ]
            rows.append(
                {
                    "case": sid,
                    "sim": profile,
                    "config": config,
                    "trace": tr,
                    "calls": calls,
                }
            )
    dest.mkdir(exist_ok=True)
    (dest / "traces.jsonl").write_text("".join(dump(row) + "\n" for row in rows))
    groups = {}
    for p in ("S0", "S1", "S2"):
        sub = [r for r in rows if r["sim"] == p]
        calls = [c for r in sub for c in r["calls"]]
        groups[p] = {
            **aggregate([r["trace"] for r in sub]),
            "tokens": sum(json.loads(c["usage"])["total_tokens"] for c in calls),
            "calls": len(calls),
        }
    summary = {
        "started_utc": start,
        "groups": groups,
        "source_sha256": {
            str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
            for d in ("multiturnlens_core", "adapters", "experiments", "datasets")
            for p in (ROOT / d).glob("*.py")
        },
        "dataset": "travel-v1",
        "model": "qwen-local",
        "inference": "同 reports/simulator_environment.json",
        "direct_api_cny": 0,
    }
    (dest / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2)
    )
    print(groups)


if __name__ == "__main__":
    main()
