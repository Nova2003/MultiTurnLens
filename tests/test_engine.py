import copy
import json
from pathlib import Path
import pytest
from datasets.generate import build, make
from multiturnlens_core.intent import Scenario, states, visible, signature
from multiturnlens_core.engine import DEFAULT, run_sync, aggregate, evaluate_turn
from multiturnlens_core.fault import controls, minimize, materialize, references_resolve
from adapters import custom


def test_families_independent():
    ds = build()
    assert len(ds) == len({s.id for s in ds}) == 96
    for f in {s.family for s in ds}:
        assert len({s.split for s in ds if s.family == f}) == 1


def test_scope_and_retired():
    s = make(11, 0)
    path = list(states(s))
    assert visible(path[2]) == {"预算": "150"}
    assert visible(path[-1]) == {"目的地": "东京", "预算": "5000"}
    assert any(
        e["value"] == "200" and e["scope"] == "meal" for e in path[-1]["expired"]
    )
    assert path[0]["expired"] == []
    relative = make(0, 0)
    e = relative.turns[-1].events[0]
    e.op = "relax"
    e.value = "+1000"
    assert visible(list(states(relative))[-1])["预算"] == "6000"


def test_total_valid_and_abstain():
    good = run_sync(make(0, 0))
    bad = copy.deepcopy(good)
    bad["turns"][1]["audit"]["status"] = "invalid"
    partial = run_sync(make(0, 0), {"max_turns": 1})
    agg = aggregate([good, bad, partial])
    assert (agg["n"], agg["complete"], agg["valid"], agg["invalid"]) == (3, 2, 1, 1)


def test_ambiguous_and_import():
    tr = run_sync(make(2, 0), {"agent": "T2"})
    assert tr["turns"][-1]["decision"]["verdict"] == "pass"
    s = make(0, 0)
    t = evaluate_turn(
        s,
        0,
        [],
        DEFAULT,
        "import",
        {"user": s.turns[0].text, "assistant": "我为你规划行程。"},
    )
    assert t["decision"]["verdict"] == "review" and t["output"]["internal"] is None


def test_counterfactual_signature_and_references():
    s = make(9, 0)
    assert len(controls(s)) == 2
    assert all(
        signature(list(states(v))[-1]) == signature(list(states(s))[-1])
        for v in controls(s)
    )
    assert not references_resolve(materialize(s, s.turns[1:], "bad"))
    m = minimize(s, DEFAULT)
    assert m["before"] == m["after"] == 5
    padded = materialize(s, s.turns[:2] + s.turns[1:], "repeat")
    reduced = minimize(padded, DEFAULT)
    assert (reduced["before"], reduced["after"]) == (6, 5)
    assert reduced["signature"] == m["signature"]
    assert not controls(make(2, 0))
    with pytest.raises(ValueError):
        minimize(s, {"mode": "api"})


def test_custom_no_oracle(monkeypatch):
    monkeypatch.setenv("MULTITURNLENS_CUSTOM_ADAPTER", "adapters.custom:demo")
    assert run_sync(make(9, 0), {"mode": "custom"})["result"]["verdict"] == "pass"


def test_paired_regression_excludes_different_snapshots():
    from multiturnlens_core.regression import compare

    case = make(9, 0)
    base = run_sync(case, {"agent": "T0"})
    fixed = run_sync(case, {"agent": "T2"})
    other = run_sync(make(9, 1))
    report = compare([base, base], [fixed, other])
    assert report["eligible"] == 1 and report["changes"]["improved"] == 1
    assert report["left_unmatched"] == [case.id] and report["right_unmatched"] == [
        other["scenario"]["id"]
    ]

    previous = copy.deepcopy(fixed)
    previous["turns"][1]["decision"]["verdict"] = "fail"
    paired = compare([other, previous], [fixed])["pairs"][0]
    assert (paired["left_idx"], paired["right_idx"], paired["change"]) == (1, 0, "same")
    assert paired["rounds"][1] == {"n": 2, "left": "fail", "right": "pass", "change": "improved"}


def test_querychat_count_grading():
    from adapters.querychat import grade
    from multiturnlens_core.intent import Scenario

    cases = json.loads(
        (Path(__file__).parents[1] / "datasets/querychat-titanic.json").read_text()
    )
    turn = Scenario.model_validate(cases[0]).turns[-1]
    for reply, verdict in [
        ("一等舱中有94名女性。", "pass"),
        ("一等舱一共有0人。", "fail"),
        ("可能有94名女性。", "review"),
        ("有94人或95人。", "review"),
        ("没有94人。", "review"),
        ("暂时无法核实。", "review"),
    ]:
        assert grade(turn, {"raw": reply, "tools": []})["verdict"] == verdict
    error = {"raw": "找不到性别列。", "tools": [{"error": "missing column"}]}
    assert grade(turn, error)["verdict"] == "fail"

    business_turn = turn.model_copy(update={"expected": "统计北京退款订单。订单数为 16。"})
    result = grade(business_turn, {"raw": "北京有 16 笔。", "tools": []})
    assert result["verdict"] == "pass" and "订单数" in result["condition"]
    comparison = {"raw": "北京共 16 笔，其中 10 笔来自小程序。", "tools": []}
    assert grade(business_turn, comparison)["verdict"] == "review"


def test_batch_excludes_incomplete_and_invalid_conversations_from_product_findings():
    from multiturnlens_core.batch import batch_summary
    cases = [{"title":str(i),"turns":[{},{}]} for i in range(4)]
    def turn(n, valid=True):
        return {"n":n,"audit":{"status":"valid" if valid else "review"}, "rule":{},
                "decision":{"source":"llm","verdict":"fail","dimensions":[
                    {"category":"条件变更","name":"更新受众","verdict":"fail","condition":"没有改受众"},
                    {"category":"条件保留","name":"保留活动日期","verdict":"pass","condition":"仍为周六"}]}}
    result = batch_summary(cases,[{"turns":[turn(1),turn(2)]},{"turns":[turn(1)]},{"turns":[turn(1,False),turn(2)]}])
    assert result["counts"] == {"fail":1, "incomplete":2, "review":1}
    assert result["followups"] == {"fail": 1}
    group = next(g for g in result["categories"] if g["name"]=="条件变更")
    assert (group["failed_cases"],group["tested_cases"],group["counts"]["fail"]) == (1,1,2)


def test_meeting_checks_only_track_user_requirements_even_when_copying_an_old_case():
    from multiturnlens_core.batch import prepare_cases

    cases = json.loads((Path(__file__).parents[1] / "datasets/general-dialogue.json").read_text())
    meeting = prepare_cases([cases[1]])[0]
    assert [d["category"] for d in meeting["turns"][0]["dimensions"]] == ["本轮任务"]
    assert [d["category"] for d in meeting["turns"][4]["dimensions"]] == ["局部撤回", "条件保留"]
    assert "具体钟点" in meeting["turns"][4]["dimensions"][1]["name"]
    previous = copy.deepcopy(meeting)
    for turn in previous["turns"]:
        turn["dimensions"].append({"name":"新增事实或承诺有无依据", "category":"回答依据", "criterion":"旧评分项"})
    assert prepare_cases([previous]) == [meeting]
