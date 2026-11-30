"""Freeze checks before calling the product and summarize recorded evidence across cases."""
import re
from collections import Counter

from multiturnlens_core.intent import JudgmentDimension, Scenario, states, visible


def prepare_cases(bodies):
    prepared = []
    for body in bodies:
        case = Scenario.model_validate(body)
        previous = {}
        history = {}
        for i, (turn, state) in enumerate(zip(case.turns, states(case))):
            current = visible(state)
            changed = [k for k in dict.fromkeys([*previous, *current]) if previous.get(k) != current.get(k)]
            retained = [k for k in previous if k in current and k not in changed]
            # A scenario copied from an older run can contain the retired automatic check.
            turn.dimensions = [d for d in turn.dimensions
                               if (d.category, d.name) != ("回答依据", "新增事实或承诺有无依据")]
            if not turn.dimensions:
                checks = []
                if changed and i:
                    restored = all(k in history and current.get(k) in history[k] for k in changed)
                    category = "局部撤回" if restored or all(k not in current for k in changed) else "条件变更"
                    title = ("恢复或撤回" if category == "局部撤回" else "更新") + "、".join(changed)
                else:
                    category = "本轮任务" if changed else "按提问归类"
                    first_clause = re.split(r"[，。；\n]", turn.expected.strip(), maxsplit=1)[0]
                    title = "回应首轮请求" if changed else "本轮 · " + (first_clause or "回应请求")
                criterion = turn.expected.strip() or "完成用户本轮明确提出的请求。"
                if changed and i:
                    criterion = ("核对本轮对「" + "、".join(changed) + "」的变更以及本轮明确要求的交付。"
                                 "其他历史条件由保留项独立评判，以当前账本为准；按用户要求接受简短确认或完整答复。")
                checks.append(JudgmentDimension(name=title[:40], category=category, criterion=criterion))
                if retained or (i and not current and not previous):
                    title = "保留" + "、".join(retained) if retained else "延续此前的有效要求"
                    checks.append(JudgmentDimension(name=title[:40], category="条件保留", criterion=(
                        "核对仍有效的条件。只需简短确认或回答插话时，省略其他条件可以通过；"
                        "本轮要求交付完整成果时才需体现在成果中。不要将已撤回的条件当作当前要求。")))
                turn.dimensions = checks
            for key, value in current.items():
                history.setdefault(key, set()).add(value)
            previous = current
        prepared.append(case.model_dump())
    return prepared


def observed_checks(turn):
    decision = turn["decision"]
    if turn["audit"]["status"] != "valid" or decision["source"] == "simulator_review":
        return [("提问有效性", "实际提问与场景的对应关系", "review", "核实本轮提问后再判断产品。")]
    checks = [(d.get("category") or d["name"], d["name"], d["verdict"],
               d.get("uncertainty") or d.get("condition") or "")
              for d in decision.get("dimensions", [])]
    # The stored final verdict already incorporates hard business checks.
    for d in turn["rule"].get("checks", []):
        checks.append(("硬性规则", d["field"], d["verdict"], f"预期 {d['expected']}，实际 {d['actual']}"))
    if not checks or decision["verdict"] not in {c[2] for c in checks}:
        checks.append(("本轮任务", decision.get("criterion") or "本轮要求", decision["verdict"],
                       decision.get("uncertainty") or decision.get("condition") or ""))
    return checks


def batch_summary(cases, traces):
    counts = Counter()
    followups = Counter()
    groups = {}
    rows = []
    for idx, case in enumerate(cases):
        turns = traces[idx]["turns"] if idx < len(traces) else []
        complete = len(turns) == len(case["turns"])
        valid = all(t["audit"]["status"] == "valid" for t in turns)
        verdicts = {t["decision"]["verdict"] for t in turns}
        status = ("incomplete" if not complete else "review" if not valid else
                  "fail" if "fail" in verdicts else "review" if "review" in verdicts else "pass")
        counts[status] += 1
        issues = []
        # Partial/invalid conversations stay visible, without attributing their issues to the product.
        if complete and valid:
            if len(turns) > 1:
                later = {t["decision"]["verdict"] for t in turns[1:]}
                followups["fail" if "fail" in later else "review" if "review" in later else "pass"] += 1
            for turn in turns:
                for category, name, verdict, reason in observed_checks(turn):
                    if verdict == "not_applicable":
                        continue
                    group = groups.setdefault(category, {"cases": set(), "failed_cases": set(), "counts": Counter()})
                    group["cases"].add(idx)
                    group["counts"][verdict] += 1
                    if verdict == "fail":
                        group["failed_cases"].add(idx)
                    if verdict != "pass":
                        issues.append({"round": turn["n"], "category": category, "name": name, "verdict": verdict, "reason": reason})
        elif not valid:
            for t in turns:
                if t["audit"]["status"] != "valid":
                    issues.append({"round": t["n"], "name": "提问有效性", "verdict": "review", "reason": "实际提问需要复核。"})
        rows.append({"idx": idx, "title": case["title"], "status": status, "recorded": len(turns),
                     "planned": len(case["turns"]), "issues": issues})
    return {"planned": len(cases), "counts": dict(counts), "cases": rows, "followups": dict(followups),
            "categories": [{"name": name, "tested_cases": len(g["cases"]), "failed_cases": len(g["failed_cases"]),
                            "counts": dict(g["counts"])} for name, g in groups.items()]}
