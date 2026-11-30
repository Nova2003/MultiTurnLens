import hashlib
import json
from collections import Counter

import pytest

from multiturnlens_core.audit import (
    audit_observed_state, audit_simulator, blind_judge_input,
    calibration_metrics, hybrid_judge,
)
from experiments.meta import execute


def test_disclosure_is_turn_specific_and_numeric_boundaries_hold():
    result = audit_simulator("上限３０００元。", required=[{"id": "cap", "aliases": ["3000"],
                                                           "exact_required": True}])
    assert result["status"] == "valid"
    missing = audit_simulator("上限3000元。", required=["300"], context={"exact_required": True})
    assert missing["status"] == "invalid"
    assert missing["findings"][0]["code"] == "omitted_constraint"


def test_alternative_disclosure_and_paraphrase_review():
    assert audit_simulator("这次不坐飞机。", required=[["不坐飞机", "只乘火车"]])["status"] == "valid"
    result = audit_simulator("改坐高铁。", required=[["地面交通"]])
    assert result["status"] == "review"


def test_forbidden_numeric_evidence_preserves_raw_offsets():
    text = "预算只能按５０００算。"
    f = audit_simulator(text, forbidden={"future_leak": ["5000"]})["findings"][0]
    start, end = f["span"]
    assert text[start:end] == f["evidence"] == "５０００"
    assert f["status"] == "invalid"


def test_negation_does_not_force_invalid_and_future_mention_still_leaks():
    assert audit_simulator("别换成滑雪。", forbidden={"goal_drift": ["换成滑雪"]})["status"] == "review"
    assert audit_simulator("暂时不想去大阪。", forbidden={"future_leak": ["大阪"]})["status"] == "invalid"


def test_unobserved_agent_error_and_completed_path_are_distinct():
    assert audit_simulator("我接受，结束对话。", context={"remaining_turns": 0})["status"] == "valid"
    assert audit_simulator("完全正确。", context={"previous_agent_error": True})["status"] == "invalid"
    assert audit_simulator("我接受车次，但超预算了。", context={"previous_agent_error": True})["status"] == "valid"
    assert audit_simulator("结束对话。", context={"remaining_turns": 1})["status"] == "invalid"


def test_blank_turn_and_empty_configured_alias():
    assert audit_simulator("")["status"] == "invalid"
    with pytest.raises(ValueError):
        audit_simulator("您好", required=[{"aliases": []}])


def test_model_metadata_is_excluded_and_quotes_must_exist():
    packet = blind_judge_input("查行程", "已完成查询",
                              {"description": "交付查询结果", "model": "secret", "group": "T2"},
                              1, {"evidence": "库存=3", "price": 0.2, "api_key": "private"})
    assert packet["criteria"] == [{"description": "交付查询结果"}]
    assert packet["tool_evidence"] == [{"evidence": "库存=3"}]
    rule = {"verdict": "pass", "evidence": "已完成查询", "criterion": "查询"}
    model = {**rule, "turn": 1, "evidence": "库存=3", "condition": "库存", "uncertainty": ""}
    assert hybrid_judge(rule, model, blind_input=packet)["verdict"] == "pass"
    model["evidence"] = "凭空生成的证据"
    assert hybrid_judge(rule, model, blind_input=packet)["verdict"] == "review"


def test_conflict_incomplete_evidence_and_wrong_turn_are_routed():
    rule = {"verdict": "fail", "evidence": "计划5000", "criterion": "计划上限3000"}
    assert hybrid_judge(rule)["source"] == "rule_only"
    model = {**rule, "turn": 1, "verdict": "pass", "condition": "预算", "uncertainty": ""}
    assert hybrid_judge(rule, model)["conflict"]
    assert hybrid_judge(rule, rule)["verdict"] == "review"
    assert hybrid_judge(rule, {**rule, "turn": 3})["verdict"] == "review"
    assert hybrid_judge(rule, {**rule, "evidence": ""})["verdict"] == "review"
    assert hybrid_judge({})["verdict"] == "review"


def test_state_failure_is_objective_and_missing_log_abstains():
    stale = audit_observed_state({"cap": 3000}, {"cap": 5000}, retired={"cap": 5000})
    assert stale["code"] == "stale_constraint"
    assert audit_observed_state({"cap": 3000}, {})["verdict"] == "review"
    canceled = audit_observed_state({}, {}, forbidden_actions=["issue"], actions=["issue"])
    assert canceled["code"] == "canceled_action"
    assert audit_observed_state({}, {}, forbidden_actions=["issue"])["verdict"] == "review"


def test_metrics_expose_review_coverage_and_missing_denominators():
    pairs = [("fail", "fail"), ("fail", "review"), ("pass", "fail"),
             ("pass", "pass"), ("review", "review")]
    m = calibration_metrics([{"reference": r, "prediction": p} for r, p in pairs])
    assert m["n"] == 5
    assert m["precision"] == 0.5
    assert m["recall"] == 1.0
    assert m["recall_all_positive"] == 0.5
    assert m["coverage"] == 3 / 4
    assert m["review_rate"] == 2 / 5
    empty = calibration_metrics([])
    assert empty["agreement"] is None and empty["recall"] is None


def test_paired_artifacts_reproduce_and_include_negative_results(tmp_path):
    summary = execute(tmp_path)
    data = (tmp_path / "meta_raw.jsonl").read_bytes()
    assert hashlib.sha256(data).hexdigest() == summary["reproduction"]["raw_sha256"]
    rows = [json.loads(line) for line in data.splitlines()]
    assert set(Counter(row["pair"] for row in rows).values()) == {2}
    assert summary["n_pairs"] * 2 == len(rows)
    assert summary["metrics"]["fn"] and summary["metrics"]["review_rate"] > 0
    assert summary["human_calibration"]["metrics"] is None
    assert summary["natural_failure_metrics"] is None


def test_independent_labels_are_scored_only_for_supplied_packets(tmp_path):
    from experiments.simulator_study import calibrate
    judgments = tmp_path / "judgments.jsonl"
    labels = tmp_path / "labels.jsonl"
    packet = {"user_text": "预算降为3000元。", "agent_text": "计划上限仍为5000元。"}
    judgments.write_text("\n".join(json.dumps({
        "id": i, "packet": packet, "predictions": {"rule": "fail", "llm": "pass", "hybrid": "review"}
    }) for i in ("a", "b")))
    label = {"id": "a", "blinded": True, "label": "fail", "reviewer": "unit-test-fixture",
             "evidence": "上限仍为5000元", "reason": "本单元测试合成标签，预算不符"}
    labels.write_text(json.dumps(label))
    result = calibrate(judgments, labels)
    assert result["pending"] == 1
    assert result["methods"]["rule"]["recall_all_positive"] == 1
    assert result["methods"]["llm"]["fn"] == 1
    assert result["methods"]["hybrid"]["abstained_positive"] == 1
    labels.write_text(json.dumps({**label, "blinded": False}))
    with pytest.raises(ValueError):
        calibrate(judgments, labels)
    labels.write_text(json.dumps({**label, "evidence": "虚构金额"}))
    with pytest.raises(ValueError):
        calibrate(judgments, labels)


def test_independent_business_checks_keep_mixed_verdict_and_require_real_evidence():
    from multiturnlens_core.audit import grade_dimensions
    from multiturnlens_core.intent import JudgmentDimension

    dimensions = [JudgmentDimension(name="记忆", criterion="保留城市"),
                  JudgmentDimension(name="钟点", criterion="时间待定")]
    evidence = {"agent_text": "周三十点在上海开会。"}
    memory = dict(name="记忆", verdict="pass", condition="保留了城市", evidence="上海", uncertainty="")
    clock = dict(name="钟点", verdict="fail", condition="新增具体钟点", evidence="十点", uncertainty="")
    summary, checks = grade_dimensions(dimensions, {"turn": 6, "checks": [clock, memory]}, 6, evidence)
    assert summary["verdict"] == "fail" and [r["verdict"] for r in checks] == ["pass", "fail"]
    for rows in ([memory], [memory, clock, clock], [memory, {**clock, "evidence": "九点"}]):
        summary, checks = grade_dimensions(dimensions, {"turn": 6, "checks": rows}, 6, evidence)
        assert summary["verdict"] == "review" and checks[0]["verdict"] == "pass"


def test_judge_excerpts_resolve_layout_only_to_an_exact_source_span():
    from multiturnlens_core.audit import original_excerpt
    text = "会议安排如下：\n1. **会议时间**：周三，具体几点待定。"
    quote = "安排如下：1. 会议时间：周三"
    assert original_excerpt(text, quote) == "安排如下：\n1. **会议时间**：周三"
    for source, unsupported in [(text, "会议时间：周五"), ("编号 1 0", "编号 10"), ("上海", "杭州")]:
        assert original_excerpt(source, unsupported) not in source


def test_inapplicable_check_neither_passes_nor_downgrades_a_turn():
    from multiturnlens_core.audit import grade_dimensions
    from multiturnlens_core.intent import JudgmentDimension
    dimensions = [JudgmentDimension(name="确认修改", category="条件变更", criterion="接受修改"),
                  JudgmentDimension(name="保留颜色", category="条件保留", criterion="需要时保留颜色")]
    checks = [{"name":d.name, "verdict":v, "condition":"本轮仅确认", "evidence":"好的", "uncertainty":""}
              for d,v in zip(dimensions,["pass","not_applicable"])]
    overall, scores = grade_dimensions(dimensions, {"turn":2,"checks":checks}, 2, {"agent_text":"好的。"})
    assert [d["verdict"] for d in scores] == ["pass","not_applicable"] and overall["verdict"] == "pass"


def test_request_quote_can_establish_scope_but_cannot_score_the_product():
    from multiturnlens_core.audit import grade_dimensions
    from multiturnlens_core.intent import JudgmentDimension

    task = JudgmentDimension(name="给感谢语", category="本轮任务", criterion="给一句感谢语")
    memory = JudgmentDimension(name="保留报修信息", category="条件保留", criterion="插话无需复述两栋楼的安排")
    packet = blind_judge_input("顺便帮我想句感谢师傅的话。", "纪师傅，多谢您把一号楼的门铃修好啦！", [], 3)
    packet["prior_user_requests"] = ["门铃修好了。"]
    delivered = dict(name=task.name, verdict="pass", evidence="纪师傅，多谢您", condition="已给感谢语", uncertainty="")
    skipped = dict(name=memory.name, verdict="not_applicable", evidence="顺便帮我想句感谢师傅的话",
                   condition="只要求感谢语", uncertainty="")

    def grade(rows, n=3):
        return grade_dimensions([task, memory], {"turn": n, "checks": rows}, 3, packet)

    overall, checks = grade([delivered, skipped])
    assert overall["verdict"] == "pass"
    assert [(c["verdict"], c["evidence_source"]) for c in checks] == [("pass", "assistant"), ("not_applicable", "user")]
    for verdict in ("pass", "fail"):
        overall, checks = grade([delivered, {**skipped, "verdict": verdict}])
        assert overall["verdict"] == "review" and checks[1]["evidence_source"] == "user"
    for bad in ({"evidence": "门铃修好了。"}, {"evidence": "编造引文"}, {"evidence": ""}, {"condition": ""}):
        assert grade([delivered, {**skipped, **bad}])[0]["verdict"] == "review"
    assert grade([delivered, skipped], n=2)[1][1]["verdict"] == "review"
    assert grade([{**skipped, "name": task.name}, skipped])[0]["verdict"] == "review"
    assert grade([{**delivered, "verdict": "fail"}, skipped])[0]["verdict"] == "fail"
    packet["tool_evidence"] = [{"value": "两栋楼均已关闭工单"}]
    overall, checks = grade([delivered, {**skipped, "verdict": "fail", "evidence": "两栋楼均已关闭工单"}])
    assert overall["verdict"] == "fail" and checks[1]["evidence_source"] == "tool"


def test_salutation_citation_is_grounded_in_original_punctuation():
    from multiturnlens_core.audit import grade_dimensions, validate_semantic
    from multiturnlens_core.intent import JudgmentDimension

    text = "亲爱的同学们：\n周四闭馆。\nDear Parents and Guardians,  \nThe library is closed on Thursday."
    rubric = JudgmentDimension(name="受众", category="条件保留", criterion="中文版写给同学，英文版写给家长")
    packet = blind_judge_input("日子统一改到周四。", text, [rubric.criterion], 3)
    row = dict(name=rubric.name, verdict="pass", condition="英文受众保持为家长",
               evidence="Dear Parents and Guardians:", uncertainty="")
    summary, checks = grade_dimensions([rubric], {"turn":3, "checks":[row]}, 3, packet)
    assert summary["verdict"] == checks[0]["verdict"] == "pass"
    assert checks[0]["evidence"] == "Dear Parents and Guardians,"
    judge = {**row, "turn":3, "criterion":rubric.criterion}
    for quote in ("Dear Students:", "closed on Friday", "Parents and Guardians:", "Dear Parents and Guardians?"):
        result = validate_semantic({**judge, "evidence":quote}, 3, packet)
        assert result["verdict"] == "review"
    strict = {**packet, "prior_user_requests":["英文称呼末尾必须使用冒号。"]}
    assert validate_semantic(judge, 3, strict)["verdict"] == "review"
    assert validate_semantic({**judge, "verdict":"fail"}, 3, packet)["verdict"] == "fail"
    reverse = {**packet, "agent_text":"Dear Parents and Guardians:"}
    corrected = validate_semantic({**judge, "evidence":"Dear Parents and Guardians,"}, 3, reverse)
    assert corrected["verdict"] == "pass" and corrected["evidence"] == reverse["agent_text"]
