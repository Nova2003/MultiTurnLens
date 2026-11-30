import argparse
from pathlib import Path
import hashlib
import json
from datetime import datetime, timezone
from multiturnlens_core.fault import minimize, materialize
from multiturnlens_core.engine import DEFAULT
from multiturnlens_core.storage import ROOT, db, init
from datasets.generate import make


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    dest = parser.parse_args().output
    if dest.exists():
        raise ValueError("请选择新的结果文件名")
    dest.parent.mkdir(parents=True, exist_ok=True)
    init()
    case = make(9, 0)
    padded = materialize(case, case.turns[:2] + case.turns[1:], "repeat")
    output = {
        "executed_utc": datetime.now(timezone.utc).isoformat(),
        "code_sha256": hashlib.sha256(
            (ROOT / "multiturnlens_core/fault.py").read_bytes()
        ).hexdigest(),
        "groups": [],
    }
    for mode, s in [("mock", case), ("mock", padded), ("local", padded)]:
        run = "fault-study-" + output["executed_utc"] + s.id + mode
        settings = {**DEFAULT, "mode": mode}
        result = minimize(s, settings, run)
        with db() as c:
            calls = [
                dict(row)
                for row in c.execute(
                    "SELECT model,role,request,response,usage,cost FROM ledger WHERE run=? ORDER BY id",
                    (run,),
                )
            ]
        output["groups"].append(
            {
                "mode": mode,
                "settings": settings,
                "input": s.model_dump(),
                "result": result,
                "calls": calls,
            }
        )
        print(
            mode,
            s.id,
            result.get("before"),
            result.get("after"),
            result.get("reason"),
            len(calls),
            flush=True,
        )
    dest.write_text(json.dumps(output, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
