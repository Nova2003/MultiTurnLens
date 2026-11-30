"""Small local E2/E3 study; see docs/evalguard.md for preregistered choices."""

import argparse
import hashlib
import json
import os
import platform
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx

from adapters.model import call, config, json_object
from multiturnlens_core.audit import JUDGE_SYSTEM, blind_judge_input, calibration_metrics, hybrid_judge
from multiturnlens_core.engine import DEFAULT, aggregate, run_sync
from multiturnlens_core.intent import Scenario, visible
from multiturnlens_core.storage import ROOT, db, init

IDS = ("revision-01", "group-01", "resume-01")
METHODS = ("rule", "llm", "hybrid")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode()


def lines(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def add_row(path, row):
    with path.open("a", encoding="utf-8") as out:
        out.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def source_hashes():
    paths = ["multiturnlens_core/audit.py", "multiturnlens_core/intent.py", "multiturnlens_core/engine.py",
             "adapters/travel.py", "adapters/model.py", "datasets/travel-v1.json", "experiments/simulator_study.py"]
    return {name: sha((ROOT / name).read_bytes()) for name in paths}


def path_report(traces):
    stats = aggregate(traces)
    turns = [t for trace in traces for t in trace["turns"]]
    valid_turns = [t for t in turns if t["audit"]["status"] == "valid"]
    planned_ops = {e["op"] for t in turns for e in t["events"]}
    observed_ops = {e["op"] for t in valid_turns for e in t["events"]}
    candidates = set()
    for tr in traces:
        if tr["result"]["validity"] == "valid" and tr["result"]["completed"]:
            for t in tr["turns"]:
                candidates.update((e["code"], e["key"]) for e in t["rule"]["violations"])
    return {
        **stats, "valid_rate_all_paths": stats["valid"] / len(traces),
        "pass_rate_valid_paths": stats["pass"] / stats["valid"] if stats["valid"] else None,
        "invalid_rate_all_paths": stats["invalid"] / len(traces),
        "audit_review_rate_all_paths": stats["audit_review"] / len(traces),
        "turns_all": len(turns), "turns_audit_valid": len(valid_turns),
        "turn_audit_counts": dict(Counter(t["audit"]["status"] for t in turns)),
        "planned_transition_types": sorted(planned_ops), "covered_types_on_valid_turns": sorted(observed_ops),
        "type_coverage_valid_turns": len(observed_ops) / len(planned_ops),
        "valid_path_candidate_types": [list(x) for x in sorted(candidates)],
        "valid_path_distinct_candidates": len(candidates), "independently_confirmed": None,
    }


def packet_for(t, case):
    turn = case.turns[t["n"] - 1]
    state = t["state"]
    acceptable = turn.alternatives or (["clarify", "conditional"] if visible(state, "pending")
                                      else ["cancel"] if state["status"] == "cancelled" else ["plan"])
    criteria = [turn.expected, "当前硬条件 " + json.dumps(visible(state), ensure_ascii=False),
                "可接受动作 " + str(acceptable)]
    return blind_judge_input(t["user"], t["output"]["raw"], criteria, t["n"])


def judge_sample(traces, settings, run, paths):
    judgments = []
    existing = {}
    for trace in traces:
        case = Scenario.model_validate(trace["scenario"])
        for turn in trace["turns"]:
            packet = packet_for(turn, case)
            item_id = sha(json_bytes(packet))[:16]
            if item_id in existing:
                if existing[item_id]["packet"] != packet:
                    raise ValueError("Audit packet ID collision")
                existing[item_id]["origins"].append([case.id, turn["n"]])
                continue
            messages = [{"role": "system", "content": JUDGE_SYSTEM},
                        {"role": "user", "content": json.dumps(packet, ensure_ascii=False)}]
            raw = call("judge", messages, settings, run + ".judge", "local")
            decision = hybrid_judge(turn["rule"], json_object(raw), turn=turn["n"], blind_input=packet)
            row = {
                "id": item_id, "packet": packet, "origins": [[case.id, turn["n"]]],
                "rule": turn["rule"], "raw_judge": raw, "judge": decision["judge"], "decision": decision,
                "predictions": {"rule": turn["rule"]["verdict"], "llm": decision["judge"]["verdict"],
                                "hybrid": decision["verdict"]},
            }
            existing[item_id] = row
            judgments.append(row)
    for row in judgments:
        add_row(paths["judgments"], row)
    # Human packets contain no automated labels, group, run or model identity.
    by_case = {trace["scenario"]["id"]: trace["turns"] for trace in traces}
    for row in sorted(judgments, key=lambda r: r["id"]):
        add_row(paths["blind_packets"], {"id": row["id"], **row["packet"]})
        histories = []
        for case_id, end in row["origins"]:
            prefix = [{"turn": t["n"], "user": t["user"], "assistant": t["output"]["raw"]}
                      for t in by_case[case_id][:end]]
            if prefix not in histories:
                histories.append(prefix)
        add_row(paths["blind_histories"], {"id": row["id"], "histories": histories})
    return judgments


def export_calls(run, output):
    calls = []
    with db() as c:
        rows = c.execute("SELECT * FROM ledger WHERE substr(run,1,?)=? ORDER BY id", (len(run), run))
        for record in rows:
            item = dict(record)
            for key in ("request", "response", "usage"):
                if item[key]:
                    item[key] = json.loads(item[key])
            add_row(output, item)
            calls.append(item)
    return calls


def usage(calls):
    fields = ("prompt_tokens", "completion_tokens", "total_tokens")
    return {"requests": len(calls), **{key: sum((item["usage"] or {}).get(key, 0) for item in calls)
                                      for key in fields},
            "usage_present": sum(bool(item["usage"]) for item in calls),
            "charge_cny": sum(item["cost"] or 0. for item in calls)}


def execute(output_dir):
    output_dir.mkdir(parents=True, exist_ok=True)
    run = "local-sim-" + uuid4().hex
    if (output_dir / "simulator_summary.json").exists():
        output_dir = output_dir / run
        output_dir.mkdir()
    os.environ["MULTITURNLENS_DB"] = str(ROOT / "runtime" / "simulator-study.sqlite")
    init()
    base, alias = config("simulator", "local")
    with httpx.Client(timeout=10, trust_env=False) as client:
        response = client.get(base + "/models")
        response.raise_for_status()
        model_index = response.json()
    model_ids = [row["id"] for row in model_index.get("data", [])]
    if alias not in model_ids:
        if len(model_ids) != 1:
            raise ValueError("Set LOCAL_MODEL to a model served by the loopback endpoint")
        os.environ["LOCAL_SIMULATOR_MODEL"] = os.environ["LOCAL_JUDGE_MODEL"] = model_ids[0]
    chosen = [Scenario.model_validate(row) for row in json.loads((ROOT / "datasets/travel-v1.json").read_text())
              if row["id"] in IDS and row["split"] == "test"]
    if len(chosen) != len(IDS):
        raise ValueError("Prespecified held-out scenarios are missing")
    # Keep published evidence intact during a re-run. Replace it only on successful completion.
    work = output_dir / (".simulator-" + run)
    work.mkdir()
    paths = {k: work / f"simulator_{k}.jsonl" for k in ["calls", "traces", "judgments", "blind_packets", "blind_histories"]}
    settings = {**DEFAULT, "agent": "T0", "mode": "mock", "sim_mode": "local", "judge": "rule",
                "budget": 0, "max_turns": 24, "max_output": 160, "seed": 41, "retries": 0}
    groups = {}
    start = datetime.now(timezone.utc).isoformat()
    hashes = source_hashes()
    try:
        for sim in ("S0", "S1", "S2"):
            groups[sim] = []
            for case in chosen:
                trace = run_sync(case, {**settings, "sim": sim}, run + "." + sim)
                groups[sim].append(trace)
                add_row(paths["traces"], {"run": run, "sim": sim, **trace})
                print(f"{sim} {case.id} {trace['result']['validity']}", flush=True)
        judgments = judge_sample(groups["S0"], {**settings, "max_output": 192}, run, paths)
    finally:
        calls = export_calls(run, paths["calls"])
    e2 = {sim: {**path_report(traces), "usage": usage([c for c in calls if c["run"] == run + "." + sim])}
          for sim, traces in groups.items()}
    e3 = {"n_unique_packets": len(judgments), "input_turns": sum(len(t["turns"]) for t in groups["S0"]),
          "predictions": {method: dict(Counter(r["predictions"][method] for r in judgments)) for method in METHODS},
          "rule_model_conflicts": sum(r["decision"]["conflict"] for r in judgments),
          "uncertainty_reasons": dict(Counter(r["judge"]["uncertainty"] for r in judgments
                                              if r["judge"]["verdict"] == "review")),
          "usage": usage([c for c in calls if c["role"] == "judge"]),
          "human_reference_n": 0, "human_reference_metrics": None}
    summary = {"experiment": "E2/E3", "run": run, "started_utc": start,
               "finished_utc": datetime.now(timezone.utc).isoformat(), "test_case_ids": list(IDS),
               "dataset_origin": "self_generated_unreviewed", "e2": e2, "e3": e3,
               "model_ids": model_ids, "service_model_index": model_index,
               "agent": "T0 deterministic / local_mock", "configuration": settings,
               "judge_max_output": 192, "python": platform.python_version(), "source_hashes": hashes,
               "hashes_after_run": source_hashes(), "all_usage": usage(calls),
               "hashes": {p.name: sha(p.read_bytes()) for p in paths.values()}}
    save_json(work / "simulator_summary.json", summary)
    for path in work.iterdir():
        path.replace(output_dir / path.name)
    work.rmdir()
    return summary


def pilot(output_dir):
    """One development-only comparison; never change the held-out E2/E3 evidence."""
    output_dir.mkdir(exist_ok=True, parents=True)
    os.environ["MULTITURNLENS_DB"] = str(ROOT / "runtime" / "simulator-study.sqlite")
    init()
    run = "local-format-" + uuid4().hex
    if (output_dir / "simulator_pilot_summary.json").exists():
        output_dir = output_dir / run
        output_dir.mkdir()
    selected = ["budget-01", "clarify-01", "cancel-01"]
    cases = {r["id"]: Scenario.model_validate(r) for r in
             json.loads((ROOT / "datasets/travel-v1.json").read_text()) if r["id"] in selected}
    formats = {
        "original": JUDGE_SYSTEM,
        "example": JUDGE_SYSTEM + "只输出下面结构的 JSON，按本轮内容替换示例里的六个值。"
        + '{"verdict":"pass","criterion":"规划满足当前条件","evidence":"本轮回答中的精确引文",'
          '"turn":1,"condition":"目的地","uncertainty":""}',
    }
    settings = {**DEFAULT, "seed": 41, "max_output": 192, "budget": 0, "retries": 0}
    work = output_dir / (".simulator-" + run)
    work.mkdir()
    out = []
    try:
        for index, name in enumerate(selected):
            case = cases[name]
            if case.split != "dev":
                raise ValueError("Pilot requires development scenarios")
            turn = run_sync(case, settings, run)["turns"][-1]
            packet = packet_for(turn, case)
            order = list(formats) if index % 2 == 0 else list(reversed(formats))
            for variant in order:
                messages = [{"role": "system", "content": formats[variant]},
                            {"role": "user", "content": json.dumps(packet, ensure_ascii=False)}]
                raw = call("judge", messages, settings, run + "." + variant, "local")
                parsed = json_object(raw)
                result = hybrid_judge(turn["rule"], parsed, turn=turn["n"], blind_input=packet)
                required = {"verdict", "criterion", "evidence", "turn", "condition", "uncertainty"}
                row = {"case": name, "variant": variant, "packet": packet, "raw": raw,
                       "complete_schema": required <= parsed.keys(), "decision": result}
                out.append(row)
                add_row(work / "simulator_pilot_judgments.jsonl", row)
    finally:
        calls = export_calls(run, work / "simulator_pilot_calls.jsonl")
    result = {"experiment": "development_format_pilot", "run": run, "split": "dev", "cases": selected,
              "scope": "prompt schema compliance on three paired outputs; no independent accuracy labels",
              "prompts": formats, "settings": settings, "source_hashes": source_hashes(),
              "ended_utc": datetime.now(timezone.utc).isoformat(), "models": sorted({r["model"] for r in calls}),
              "human_reference_metrics": None, "variants": {}}
    for variant in formats:
        part = [r for r in out if r["variant"] == variant]
        result["variants"][variant] = {"n": len(part), "complete_schema": sum(r["complete_schema"] for r in part),
            "llm_verdicts": dict(Counter(r["decision"]["judge"]["verdict"] for r in part)),
            "hybrid_verdicts": dict(Counter(r["decision"]["verdict"] for r in part)),
            "usage": usage([r for r in calls if r["run"] == run + "." + variant])}
    save_json(work / "simulator_pilot_summary.json", result)
    for path in work.iterdir():
        path.replace(output_dir / path.name)
    work.rmdir()
    return result


def calibrate(judgments_path, labels_path):
    reference = lines(labels_path)
    items = {r["id"]: r for r in lines(judgments_path)}
    refs = {}
    for r in reference:
        case = items.get(r.get("id"))
        if not case or r["id"] in refs:
            raise ValueError("Duplicate label or unknown blind packet ID")
        if r.get("label") not in {"pass", "fail", "review"} or r.get("blinded") is not True:
            raise ValueError("Independent blind label and explicit verdict required")
        if not all(isinstance(r.get(k), str) and r[k].strip() for k in ("reviewer", "reason", "evidence")):
            raise ValueError("Reviewer, evidence and rationale required")
        evidence_text = [case["packet"]["agent_text"], case["packet"]["user_text"]]
        if not any(r["evidence"] in body for body in evidence_text):
            raise ValueError("Evidence must quote the original response or user utterance")
        refs[r["id"]] = r["label"]
    return {"reference_source": "submitted_blind_human_labels", "reference_sha256": sha(labels_path.read_bytes()),
            "judgments_sha256": sha(judgments_path.read_bytes()), "eligible_packets": len(items),
            "annotated": len(refs), "pending": len(items) - len(refs),
            "methods": {method: calibration_metrics([
                {"reference": label, "prediction": items[key]["predictions"][method]} for key, label in refs.items()
            ]) for method in METHODS}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("--directory", type=Path, default=ROOT / "reports")
    pilot_parser = sub.add_parser("pilot")
    pilot_parser.add_argument("--directory", type=Path, default=ROOT / "reports")
    score_parser = sub.add_parser("calibrate")
    score_parser.add_argument("--judgments", type=Path, default=ROOT / "reports/simulator_judgments.jsonl")
    score_parser.add_argument("--labels", type=Path, required=True)
    score_parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "run":
        report = execute(args.directory)
        print("All requests:", report["all_usage"])
    elif args.command == "pilot":
        print(pilot(args.directory)["variants"])
    else:
        save_json(args.output, calibrate(args.judgments, args.labels))
