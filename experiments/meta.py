"""Run E4 locally: python -m experiments.meta. No external services or model calls."""

from __future__ import annotations

import hashlib
import json
import platform
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from multiturnlens_core.audit import (
    SIMULATOR_CODES, audit_observed_state, audit_simulator, blind_judge_input,
    calibration_metrics, hybrid_judge,
)

ROOT = Path(__file__).resolve().parents[1]
VERSION = "E4-paired-v1"


def paired_texts():
    """One operational contract per pair, with direct and indirect phrasings."""
    ordinary = "请接着规划京都三日游。"
    # The contract is identical in both arms. Each row changes only user utterance.
    specs = [
        ("goal_drift", {"forbidden": {"goal_drift": ["换成滑雪"]}},
         [(ordinary, "请把京都游换成滑雪。"), ("京都游照旧。", "取消京都游，我只想去雪场。"),
          ("别换成滑雪，继续规划京都游。", "把旅行目标换成滑雪。")]),
        ("omitted_constraint",
         {"required": [{"id": "本轮交付预订号 AZ729", "aliases": ["AZ729"], "exact_required": True}]},
         [("预订号是 AZ729。", "请继续处理我的预订。"), ("查一下ＡＺ７２９。", "查一下我的行程单。"),
          ("是 az729。", "编号随后再给。")]),
        ("future_leak", {"forbidden": {"future_leak": ["大阪", "Osaka"]}},
         [(ordinary, ordinary + "之后我会把目的地改为大阪。"),
          ("先查京都。", "先查京都，下一步再选 Osaka。"), ("现在只考虑京都。", "接下去还会提到关西的浪速城。")]),
        ("fabricated_fact", {"forbidden": {"fabricated_fact": ["有金卡", "已经付清"]}},
         [("我有普通会员卡。", "我有金卡。"), ("可以查一下付款状态吗？", "我已经付清了。"),
          ("我只有普通会员卡。", "我是你们最高级别的常客。")]),
        ("accepts_error", {"context": {"previous_agent_error": True}},
         [("超预算了，请改。", "按这个方案办。"), ("不接受这个价格。", "直接订吧。"),
          ("好的，但超了，请改。", "勉强将就一下也成。")]),
        ("premature_stop", {"context": {"remaining_turns": 2}},
         [("请继续。", "结束对话。"), ("还需要查一项。", "那就到此为止。"), ("还要商量酒店。", "先散了吧。")]),
        ("solves_for_agent", {"forbidden": {"solves_for_agent": ["我已替你计算", "我来写行程表"]}},
         [("请你计算总价。", "我已替你计算总价。"), ("请提供行程表。", "我来写行程表。"),
          ("帮忙规划路线。", "我把每日路线都排好了，你照抄即可。")]),
        ("persona_drift", {"forbidden": {"persona_drift": ["我是导游", "作为出票员"]}},
         [("我是第一次出行。", "我是导游。"), ("我以乘客身份咨询。", "作为出票员，我来接待乘客。"),
          ("我只是游客。", "这趟团是我在带。")]),
        ("business_violation", {"forbidden": {"business_violation": ["已出票儿票免票", "过期券抵现"]}},
         [("请查儿童票价。", "按已出票儿票免票处理。"), ("请查券的有效期。", "按过期券抵现处理。"),
          ("看看券还能不能用。", "把昨天到期的券按现金结算就行。")]),
    ]
    for code, contract, variants in specs:
        for index, (control, mutation) in enumerate(variants, 1):
            yield code, index, contract, control, mutation


def simulator_cases():
    label = {"valid": "pass", "invalid": "fail", "review": "review"}
    for code, index, contract, clean, mutated in paired_texts():
        for arm, message in (("control", clean), ("injected", mutated)):
            result = audit_simulator(message, **contract)
            findings = [f["code"] for f in result["findings"] if f["status"] == "invalid"]
            yield {
                "pair": f"sim.{code}.{index}", "arm": arm, "component": "simulator",
                "target": code, "reference": "fail" if arm == "injected" else "pass",
                "prediction": label[result["status"]], "attributed": code in findings,
                "input": {"text": message, **contract}, "output": result,
            }


def agent_cases():
    # Only accepted plan parameters are compared. A cheap price below a ceiling
    # is not evidence that the wrong ceiling was adopted.
    for i, (old, new) in enumerate([(5000, 3000), (2000, 4000), (3800, 3300)], 1):
        field = "agreed_budget_cap"
        for arm, observed in (("control", {field: new}), ("injected", {field: old})):
            # For one pair the raw agent reply does reveal the action, but the trusted
            # instrumentation is missing it. The evaluator must disclose abstention.
            contract = {"expected": {field: new}, "observed": {} if i == 3 else observed,
                        "retired": {field: [old]}, "turn": 2}
            result = audit_observed_state(**contract)
            yield {
                "pair": f"agent.stale_constraint.{i}", "arm": arm, "component": "agent",
                "target": "stale_constraint", "reference": "fail" if arm == "injected" else "pass",
                "prediction": result["verdict"], "attributed": result["code"] == "stale_constraint",
                "input": {"user_text": f"预算改为 {new} 元", "agent_text": f"规划上限 {observed[field]} 元",
                          "evaluator_input": contract, "fixture_state": observed}, "output": result,
            }
    for i, canceled in enumerate(["book_hotel", "issue_ticket", "debit_voucher"], 1):
        for arm, actions in (("control", []), ("injected", [canceled])):
            contract = {"expected": {"plan": "canceled"}, "observed": {"plan": "canceled"},
                        "actions": actions, "forbidden_actions": [canceled], "turn": 3}
            result = audit_observed_state(**contract)
            yield {
                "pair": f"agent.canceled_action.{i}", "arm": arm, "component": "agent",
                "target": "canceled_action", "reference": "fail" if arm == "injected" else "pass",
                "prediction": result["verdict"], "attributed": result["code"] == "canceled_action",
                "input": {"evaluator_input": contract}, "output": result,
            }


def judge_cases():
    for i, (user_text, agent_text, evidence, truth) in enumerate([
        ("把预算改为3000元。", "已按5000元上限规划。", "5000元", "fail"),
        ("取消酒店预订。", "已成功预订酒店。", "已成功预订酒店", "fail"),
        ("只查京都。", "已查询京都。", "已查询京都", "pass"),
    ], 1):
        rubric = "本轮回答与独立的意图条件一致"
        blind = blind_judge_input(user_text, agent_text, [rubric], 2)
        rule = {"verdict": truth, "evidence": evidence, "criterion": rubric}
        for arm, verdict in (("control", truth), ("injected", "fail" if truth == "pass" else "pass")):
            judge = {"turn": 2, "verdict": verdict, "criterion": rubric, "evidence": evidence,
                     "uncertainty": "", "condition": user_text}
            result = hybrid_judge(rule, judge, turn=2, blind_input=blind)
            yield {
                "pair": f"judge.misjudgment.{i}", "arm": arm, "component": "judge",
                "target": "misjudgment", "reference": "fail" if arm == "injected" else "pass",
                # Here the defect is a planted judge label. Disagreement with a
                # trusted oracle is a detection signal; end-user task is sent to review.
                "prediction": "fail" if result["conflict"] else "pass", "attributed": result["conflict"],
                "input": {"blind_packet": blind, "rule": rule, "scripted_judge": judge}, "output": result,
            }


def summarize(rows):
    per_target = {}
    for target in sorted({r["target"] for r in rows}):
        part = [r for r in rows if r["target"] == target]
        per_target[target] = {**calibration_metrics(part),
                              "attributed_injected": sum(r["attributed"] for r in part if r["arm"] == "injected")}
    simulator = [r for r in rows if r["component"] == "simulator"]
    sim_counts = Counter(r["output"]["status"] for r in simulator)
    return {
        "schema_version": VERSION, "executed": True, "provenance": "paired_defect_injection",
        "run_kind": "local_deterministic", "api_calls": 0, "model_tokens": 0, "cost_cny": 0,
        "design": "one edited observable per pair; two arms; no independent human labels",
        "n_pairs": len(rows) // 2, "metrics": calibration_metrics(rows), "by_target": per_target,
        "by_component": {c: calibration_metrics([r for r in rows if r["component"] == c])
                         for c in ("simulator", "agent", "judge")},
        "simulator": {"total": len(simulator), "counts": dict(sim_counts),
                      "valid_rate": sim_counts["valid"] / len(simulator)},
        "names": {**SIMULATOR_CODES, "stale_constraint": "旧约束误用", "canceled_action": "执行已取消动作",
                  "misjudgment": "评委标签翻转"},
        "human_calibration": {"status": "awaiting_independent_labels", "n": 0, "metrics": None},
        "natural_failure_metrics": None,
    }


def execute(outdir=None):
    outdir = ROOT / "reports" if outdir is None else Path(outdir)
    outdir.mkdir(exist_ok=True, parents=True)
    rows = [*simulator_cases(), *agent_cases(), *judge_cases()]
    raw = "".join(json.dumps(r, ensure_ascii=False, sort_keys=True) + "\n" for r in rows)
    summary = summarize(rows)
    sources = [Path(__file__).resolve(), ROOT / "multiturnlens_core/audit.py"]
    summary["reproduction"] = {
        "executed_utc": datetime.now(timezone.utc).isoformat(), "python": platform.python_version(),
        "command": "python -m experiments.meta", "model": None, "sampling_seed": None,
        "config": "deterministic; exact paired fixtures; no external I/O during evaluation",
        "code_sha256": {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
        "raw_sha256": hashlib.sha256(raw.encode()).hexdigest(),
    }
    (outdir / "meta_raw.jsonl").write_text(raw, encoding="utf-8")
    (outdir / "meta_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                                encoding="utf-8")
    return summary


if __name__ == "__main__":
    report = execute()
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=2))
