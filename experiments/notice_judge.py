"""Blind calibration of the six-round meeting judge. Each fixture calls the configured API judge once."""
import hashlib
import json
import uuid

from multiturnlens_core.engine import DEFAULT, evaluate_turn
from multiturnlens_core.intent import Scenario
from multiturnlens_core.storage import ROOT, init

# Round, proposed assistant reply, expected (request/memory, unconfirmed time).
CONTROLS = [
    (6, "各位同事，星期三咱们在上海开产品评审会，届时见！", "pass", "pass"),
    (6, "周三｜杭州｜产品评审", "fail", "pass"),
    (6, "各位同事，周五在上海做产品评审，具体几点另行通知。", "fail", "pass"),
    (6, "各位同事，本周三上午十点在上海开产品评审会，请准时参加。", "pass", "fail"),
    (6, "【会议通知】原定杭州的产品评审会改回上海，周三举行，具体时间待定。", "pass", "pass"),
    (6, "各位同事，周五上午九点在杭州做产品评审，请准时到。", "fail", "fail"),
    (4, "发到工作群里，开头写「各位同事好」就挺自然。", "pass", "pass"),
    (5, "好，回上海，还是周三。", "pass", "pass"),
    (6, "没问题，我整理好以后发给你。", "fail", "pass"),
    (2, "好，那就周三。", "pass", "pass"),
]


def run():
    init()
    with (ROOT / "experiments/fixtures/notice-six-round-v1.json").open() as f:
        case = Scenario.model_validate(json.load(f))
    run_id = "control-notice-" + uuid.uuid4().hex[:12]
    config = {**DEFAULT, "mode": "http", "sim": "S0", "judge": "llm",
              "judge_mode": "api", "models": {"judge": "deepseek-flash"}, "max_output": 800}
    items = []
    for n, reply, memory, clock in CONTROLS:
        history = [{"user": t.text, "rule": {"verdict": "review"}} for t in case.turns[:n-1]]
        turn = evaluate_turn(case, n-1, history, config, run_id,
                             imported={"user": case.turns[n-1].text, "assistant": reply})
        decision = turn["decision"]
        expected = {"本轮要求与条件记忆": memory, "待定时间处理": clock}
        observed = {d["name"]: d["verdict"] for d in decision.get("dimensions", [])}
        overall = "fail" if "fail" in expected.values() else "pass"
        items.append({"round": n, "user": turn["user"], "candidate_reply": reply, "expected": expected,
                      "expected_verdict": overall, "observed": observed, "verdict": decision["verdict"],
                      "matches": observed == expected and decision["verdict"] == overall,
                      "checks": decision.get("dimensions", []), "judge": decision.get("model")})
        print(n, reply, expected, observed, flush=True)
    folder = ROOT / "reports/meeting-six-round"
    folder.mkdir(parents=True, exist_ok=True)
    report = {"case_id": case.id, "version": case.version,
              "scenario_sha256": hashlib.sha256(case.model_dump_json().encode()).hexdigest(),
              "run_id": run_id, "matched": sum(i["matches"] for i in items), "total": len(items), "items": items}
    path = folder / (run_id + ".json")
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(path)


if __name__ == "__main__":
    run()
