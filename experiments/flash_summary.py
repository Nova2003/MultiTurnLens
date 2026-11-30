"""Recheck the recorded Flash study offline. Run with the QueryChat Python environment."""

import hashlib
import json
import random
import re
from collections import Counter
from pathlib import Path
from urllib.request import urlopen

import duckdb
import pandas as pd
from querychat.data import tips, titanic

from multiturnlens_core.storage import db

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports/flash-multiturn"
UNIT = {"orders": "笔", "tickets": "张", "tips": "桌", "titanic": "人"}
REWEIGHT_SEEDS = (134, 9127)


def write_json(name, obj):
    (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def references():
    oracle = json.loads((OUT / "reference-counts.json").read_text())
    passenger_filters = [
        {"pclass": 3},
        {"pclass": 3, "sex": "female"},
        {"pclass": 1, "sex": "female"},
    ]
    steps = [
        {"count": n, "filters": f} for n, f in zip((491, 144, 94), passenger_filters)
    ]
    oracle["querychat-titanic-three-turns-v1"] = steps
    oracle["querychat-titanic-explicit-control-v1"] = steps[-1:]
    return oracle


def verify_count(row, expected, frame, table):
    # All actual answers marked the current count in bold. Only inspect the first
    # statement containing a bold, unit-qualified count, independent of the target number.
    body = row["reply"].split("<ul>", 1)[0]
    headline = re.search(r"\*\*(\d+)\s*" + UNIT[table] + r"\*\*", body)
    stated = int(headline[1]) if headline else None
    queries = [t for t in row["tools"] if t["name"] == "querychat_query"]
    # The observed traces have one query with a leading COUNT projection per turn.
    # Fail closed if a future trace uses joins, multiple queries or another format.
    out = {
        "reference": expected,
        "stated": stated,
        "sql_checks": [],
        "recorded_count": None,
    }
    if len(queries) != 1 or not re.match(
        r"^\s*SELECT\s+COUNT\(\*\)\s+AS\s+(\w+)",
        queries[0]["arguments"]["query"],
        re.IGNORECASE,
    ):
        out["verified"] = False
        return out
    sql = queries[0]["arguments"]["query"]
    col = re.match(r"^\s*SELECT\s+COUNT\(\*\)\s+AS\s+(\w+)", sql, re.IGNORECASE)[1]
    out["recorded_count"] = queries[0]["result"][0][col]
    with duckdb.connect(
        config={"enable_external_access": "false", "threads": "1"}
    ) as con:
        for seed in (None, *REWEIGHT_SEEDS):
            sample = frame
            if seed is not None:
                rng = random.Random(seed)
                sample = frame.loc[
                    frame.index.repeat([rng.randrange(5) for _ in frame.index])
                ].reset_index(drop=True)
            subset = sample
            for key, value in expected["filters"].items():
                subset = (
                    subset[subset[key] >= value]
                    if key == "amount"
                    else subset[subset[key] == value]
                )
            con.register(table, sample)
            result = con.execute(sql).fetchall()
            observed = int(result[0][0]) if len(result) == 1 else None
            out["sql_checks"].append(
                {"seed": seed, "expected": len(subset), "observed": observed}
            )
            con.unregister(table)
    out["verified"] = out["recorded_count"] == stated == out["sql_checks"][0][
        "expected"
    ] == expected["count"] and all(
        check["expected"] == check["observed"] for check in out["sql_checks"]
    )
    return out


def main():
    ids = json.loads((OUT / "run-index.json").read_text())
    oracle = references()
    operations = json.loads((ROOT / "datasets/querychat-operations.json").read_text())
    frames = {k: pd.DataFrame(v) for k, v in operations.items()}
    frames.update(titanic=titanic().to_native(), tips=tips().to_native())
    paths, scenarios, configurations = [], {}, {}
    for group, run_id in ids.items():
        if group == "project":
            continue
        with urlopen(
            f"http://127.0.0.1:8765/api/report/{run_id}", timeout=20
        ) as response:
            run = json.load(response)
        assert run["status"] == "done" and not run["error"]
        assert run["config"]["models"]["agent"] == "deepseek-flash"
        configurations[run_id] = run["config"]
        for idx, trace in enumerate(run["traces"]):
            case = trace["scenario"]
            scenarios[case["id"]] = case
            family = (
                "querychat" if case["domain"] == "analytics" else run["config"]["agent"]
            )
            path = {
                "group": group,
                "subject": family,
                "repeat": 2 if group.endswith("_repeat") else 1,
                "run": run_id,
                "case_index": idx,
                "scenario": case["id"],
                "title": case["title"],
                "turns": [],
            }
            for turn in trace["turns"]:
                n = turn["n"]
                record = {
                    "n": n,
                    "user": turn["user"],
                    "reply": turn["output"]["raw"],
                    "tools": turn["output"]["tools"],
                    "verdict": turn["decision"]["verdict"],
                    "action": turn["output"]["action"],
                    "fields": turn["output"]["fields"],
                    "rule": turn["rule"],
                    "audit": turn["audit"],
                    "expected": case["turns"][n - 1],
                    "latency_ms": turn["latency_ms"],
                }
                if family == "querychat":
                    table = case.get("data_table", "titanic")
                    record["count_check"] = verify_count(
                        record, oracle[case["id"]][n - 1], frames[table], table
                    )
                path["turns"].append(record)
            paths.append(path)
    (OUT / "workbench.jsonl").write_text(
        "".join(json.dumps(p, ensure_ascii=False) + "\n" for p in paths)
    )
    write_json("scenarios.json", list(scenarios.values()))
    airline = [json.loads(l) for l in (OUT / "airline.jsonl").read_text().splitlines()]
    assert len({(a["branch"], a["repeat"]) for a in airline}) == len(airline) == 6
    data = {}
    for group in ("querychat", "T0", "T2"):
        subset = [p for p in paths if p["subject"] == group]
        turns = [t for p in subset for t in p["turns"]]
        data[group] = {
            "paths": len(subset),
            "turns": len(turns),
            "scripts": len({p["scenario"] for p in subset}),
            "verdicts": dict(Counter(t["verdict"] for t in turns)),
            "finals": dict(Counter(p["turns"][-1]["verdict"] for p in subset)),
            "all_turns_pass": sum(
                all(t["verdict"] == "pass" for t in p["turns"]) for p in subset
            ),
        }
        if group == "querychat":
            data[group]["verified_counts"] = sum(
                t["count_check"]["verified"] for t in turns
            )
    air_turns = [t for a in airline for t in a["turns"]]
    expected_kept = [t for t in air_turns if not t["expected_cancelled"]]
    data["airline"] = {
        "paths": len(airline),
        "turns": len(air_turns),
        "scripts": len({a["branch"] for a in airline}),
        "state_correct": sum(t["passed"] for t in air_turns),
        "hold_turns": len(expected_kept),
        "premature_cancels": sum(
            c["name"] == "cancel_reservation" for t in expected_kept for c in t["tools"]
        ),
        "authorised_cancels": sum(
            c["name"] == "cancel_reservation"
            for t in air_turns
            if t["expected_cancelled"]
            for c in t["tools"]
        ),
    }
    used = list(configurations) + [a["run"] for a in airline]
    with db() as con:
        rows = con.execute(
            "SELECT model,status,cost,usage FROM ledger WHERE run IN ("
            + ",".join("?" for _ in used)
            + ")",
            used,
        ).fetchall()
    calls = len(rows)
    assert all(
        r["model"] == "deepseek-flash" and r["status"] == "returned" and r["usage"]
        for r in rows
    )
    inputs = sum(json.loads(r["usage"])["prompt_tokens"] for r in rows)
    outputs = sum(json.loads(r["usage"])["completion_tokens"] for r in rows)
    data["usage"] = {
        "model": "deepseek-flash",
        "calls": calls,
        "input_tokens": inputs,
        "output_tokens": outputs,
        "tokens": inputs + outputs,
        "cny": round(sum(r["cost"] for r in rows), 8),
    }
    data["design"] = {
        "unique_scripts": len(scenarios) + data["airline"]["scripts"],
        "workbench_project": ids["project"],
        "paths": len(paths) + len(airline),
        "turns": sum(len(p["turns"]) for p in paths) + len(air_turns),
        "rows": {t: len(f) for t, f in frames.items()},
        "weighted_sql_seeds": REWEIGHT_SEEDS,
    }
    data["source_sha256"] = {
        str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in [
            ROOT / "datasets/querychat-operations.json",
            ROOT / "datasets/querychat-business.json",
            ROOT / "datasets/querychat-titanic.json",
            ROOT / "benchmarks/tau2_airline/source_manifest.json",
            OUT / "scenarios.json",
            OUT / "workbench.jsonl",
            OUT / "airline.jsonl",
        ]
    }
    data["runs"] = configurations
    write_json("summary.json", data)
    print(
        json.dumps(
            {k: v for k, v in data.items() if k not in ("runs", "source_sha256")},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
