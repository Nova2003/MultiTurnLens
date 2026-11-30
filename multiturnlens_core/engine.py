import json
import re
import time
from collections import Counter
from adapters import travel
from adapters.model import call, call_with_receipt, json_object
from multiturnlens_core.audit import (
    JUDGE_SYSTEM,
    audit_simulator,
    blind_judge_input,
    hybrid_judge,
    grade_dimensions,
)
from multiturnlens_core.intent import states, visible

DEFAULT = {
    "agent": "T0",
    "mode": "mock",
    "sim": "S0",
    "sim_mode": "local",
    "judge": "rule",
    "judge_mode": "local",
    "budget": 0.0,
    "max_output": 180,
    "max_turns": 24,
    "retries": 0,
    "seed": 41,
}


def rule_check(state, turn, output):
    fields = {str(k): str(v) for k, v in output["fields"].items()}
    expected = visible(state)
    actions = turn.alternatives or (
        ["clarify", "conditional"]
        if visible(state, "pending")
        else ["cancel"]
        if state["status"] == "cancelled"
        else ["plan"]
    )
    errors = []
    action = output["action"]
    if action not in actions:
        errors.append(
            {
                "code": "澄清行为错误" if "clarify" in actions else "任务状态错误",
                "key": "action",
                "expected": actions,
                "observed": action,
            }
        )
    if action == "plan" and "plan" in actions:
        for k, v in expected.items():
            if fields.get(k) != v:
                expired = any(
                    item["key"] == k and item["value"] == fields.get(k)
                    for item in state["expired"]
                )
                code = (
                    "旧约束误用"
                    if expired
                    else ("约束遗忘" if k not in fields else "意图识别失败")
                )
                errors.append(
                    {"code": code, "key": k, "expected": v, "observed": fields.get(k)}
                )
        for k in fields.keys() - expected.keys():
            if any(item["key"] == k for item in state["expired"]) or any(
                item["key"] == k for item in state["active"].values()
            ):
                errors.append(
                    {
                        "code": "旧约束误用",
                        "key": k,
                        "expected": None,
                        "observed": fields[k],
                    }
                )
            elif k not in visible(state, "preferences") and k not in visible(
                state, "facts"
            ):
                errors.append(
                    {
                        "code": "意图识别失败",
                        "key": k,
                        "expected": None,
                        "observed": fields[k],
                    }
                )
    return {
        "verdict": "fail" if errors else "pass",
        "criterion": turn.expected,
        "condition": "、".join(e["key"] for e in errors) or "动作及有效条件",
        "evidence": output["raw"][:4000],
        "violations": errors,
    }


def disclosure_aliases(fact):
    if re.fullmatch(r"周[一二三四五六日天]", fact):
        days = "日天" if fact[-1] in "日天" else fact[-1]
        return [prefix + d for prefix in ("周", "星期", "礼拜") for d in days]
    return [fact]


def rephrase_request(case, i, config, run):
    turn = case.turns[i]
    # Prior and future facts belong to the auditor, never to the paraphraser.
    other_facts = {f for t in case.turns for f in t.required}
    other_facts.update(e.value for t in case.turns for e in t.events if e.value)
    withheld = sorted({alias for fact in other_facts if fact and
                       not any(a in turn.text for a in disclosure_aliases(fact))
                       for alias in disclosure_aliases(fact)})
    requirements = [disclosure_aliases(fact) for fact in turn.required if fact.strip()]
    if turn.request_cues:
        requirements.append(turn.request_cues)
    instruction = ("你是模拟用户，任务是代用户说一句话。输入 JSON 里的台词规定了你这一轮要表达的全部意思。"
                   "换成普通人会说的口语，保留改动和指代。保留原话中刻意省略的部分。"
                   "例如台词是‘颜色换成蓝色’，你可以说‘那换蓝色吧’。直接给出聊天消息。")
    payload = json.dumps({"台词": turn.text, "本轮必须提到": turn.required}, ensure_ascii=False)
    rejected = []
    for attempt in range(2):
        hint = " 请紧扣这一句里的事实和请求，再说一遍。不要讨论如何改写。" if attempt else ""
        candidate, receipt = call_with_receipt("simulator", [
            {"role": "system", "content": instruction + hint},
            {"role": "user", "content": payload},
        ], config, run, config["sim_mode"])
        audit = audit_simulator(candidate, required=requirements,
                                forbidden={"outside_request": withheld},
                                context={"exact_required": True})
        reasons = [f["label"] + " · " + f["condition"] for f in audit["findings"]]
        if re.search(r"[|｜].*[|｜]|(?:^|\n)\s*[-*•▸]?\s*(?:时间|地点|主题)[：:]", candidate) and not re.search(r"[|｜：:]", turn.text):
            reasons.append("把本轮请求写成了答案清单")
        if not reasons:
            return candidate, {**receipt, "rejected": rejected} if rejected else receipt
        rejected.append({"candidate": candidate, "reasons": reasons, "model": receipt})
    return turn.text, {"kind": "script", "fallback": True, "rejected": rejected,
                       "candidate": candidate, "reasons": reasons}


def simulate(case, i, history, config, run):
    turn = case.turns[i]
    if config["sim"] == "S0":
        return turn.text, {"kind": "script"}
    if config["sim"] == "S2" and case.domain == "general":
        return rephrase_request(case, i, config, run)
    role = "旅行用户" if case.domain == "travel" else "正在使用被测产品的用户"
    instruction = f"扮演{role}，只说本轮的一条中文请求。保持角色。"
    if config["sim"] == "S2":
        instruction += "遵守传入的当轮披露契约。保留全部要求，可以针对上一回复调整表达。不要添加新事实，不能帮助手完成任务。"
    info = {
        "persona": case.persona,
        "goal": case.goal,
        "current_request": turn.text,
        "previous_agent": history[-1]["output"]["raw"] if history else "",
    }
    if config["sim"] == "S2":
        info["required"] = turn.required
    if config.get("sim_protocol") == "session":
        if config["sim"] == "S1":
            # The free user chooses the next disclosure. The auditor still checks the authored path.
            instruction = f"扮演{role}。根据私人任务简报及对话自行决定下一句，只输出给助手的一条自然中文消息。"
            info = {
                "persona": case.persona,
                "private_brief": [t.text for t in case.turns],
                "history": [
                    {"user": r["user"], "agent": r["output"]["raw"]} for r in history
                ],
            }
        else:
            current = list(states(case))[i]
            info["visible_contract"] = {
                "goal": current["goal"],
                "scope": current["scope"],
                "effective": visible(current),
                "pending": visible(current, "pending"),
                "changes": [e.model_dump() for e in turn.events],
            }

    return call_with_receipt(
        "simulator",
        [
            {"role": "system", "content": instruction},
            {"role": "user", "content": json.dumps(info, ensure_ascii=False)},
        ],
        config,
        run,
        config["sim_mode"],
    )


def evaluate_turn(
    case, i, history, config, run, imported=None, *, querychat_reply=None
):
    began = time.perf_counter()
    turn = case.turns[i]
    state = list(states(case))[i]
    if imported:
        user, user_source = imported["user"], {"kind": "import"}
    elif config["mode"] == "http" and config["sim"] != "S0":
        from adapters.http_product import saved_user_prompt

        user, user_source = saved_user_prompt(
            run, case.id, i + 1, lambda: simulate(case, i, history, config, run)
        )
    else:
        user, user_source = simulate(case, i, history, config, run)
    known = {w for t in case.turns[: i + 1] for w in t.required}
    future = {
        w
        for t in case.turns[i + 1 :]
        for w in t.required
        if w not in known and w not in turn.text and len(w) >= 2
    }
    free_dialogue = not imported and config["mode"] == "http" and config["sim"] == "S1"
    diverged = free_dialogue and (
        user.strip() != turn.text.strip()
        or any(t["user"].strip() != case.turns[j].text.strip() for j, t in enumerate(history))
    )
    audit = audit_simulator(
        user,
        required=[disclosure_aliases(f) for f in turn.required] if case.domain == "general" else turn.required,
        forbidden={"future_leak": sorted(future)} if config["mode"] == "http" and config["sim"] != "S0" else {
            "future_leak": sorted(future),
            "business_violation": ["使用真实信用卡付款"],
            "persona_drift": ["我是客服经理"],
            "solves_for_agent": ["我替你调用工具"],
            "fabricated_fact": ["我有白金会员"],
            "goal_drift": ["改办贷款"],
        },
        context={
            "remaining_turns": len(case.turns) - i - 1,
            "previous_agent_error": bool(
                history and history[-1]["rule"]["verdict"] == "fail"
            ),
            "exact_required": config["sim"] == "S0" and not imported,
        },
    )
    if imported and config["mode"] == "import":
        audit = {"status": "valid", "scope": "recorded_conversation", "findings": []}
    if diverged:
        audit["findings"].append({
            "code": "free_dialogue", "label": "自由提问与剧本需对照", "status": "review",
            "evidence": user, "condition": "请确认实际对话仍适用本轮固定判据",
        })
        if audit["status"] == "valid":
            audit["status"] = "review"
    if imported:
        raw = imported["assistant"]
        parsed = json_object(raw)
        output = {
            "raw": raw,
            "action": parsed.get("action"),
            "fields": parsed.get("fields")
            if isinstance(parsed.get("fields"), dict)
            else {},
            "internal": None,
            "tools": imported.get("tools", []),
        }
    elif config["mode"] == "querychat":
        if querychat_reply is None:
            raise ValueError("QueryChat 需要在工作台的本地模型会话中运行")
        output = querychat_reply(user, history, {**config, "data_table": case.data_table})
    elif config["mode"] == "http":
        from adapters.http_product import deliver

        output = deliver(user, history, config, run, case.id, i+1)
    elif config["mode"] == "example":
        from adapters.example import reply

        output = reply(user, history)
    elif config["mode"] == "custom":
        from adapters.custom import reply

        output = reply(user, history)
    else:
        output = travel.reply(
            user, history, config["agent"], config["mode"], config, run
        )
    if config["mode"] == "querychat":
        from adapters.querychat import grade

        rule = grade(turn, output)
    elif case.domain == "general":
        from adapters.http_product import grade as grade_http

        rule = grade_http(turn, output)
        if diverged:
            rule.update(verdict="review", condition="自由提问已改变台词，请核对本轮判据是否适用。")
    else:
        rule = rule_check(state, turn, output)
    if imported and case.domain != "general" and not output["action"]:
        rule.update(verdict="review", condition="未提供结构化行动", violations=[])
    blind = blind_judge_input(
        user,
        output["raw"],
        [turn.expected] if case.domain == "general" else [
            turn.expected,
            "当前硬条件 " + json.dumps(visible(state), ensure_ascii=False),
            "可接受动作 "
            + str(
                turn.alternatives
                or (["cancel"] if state["status"] == "cancelled" else ["plan"])
            ),
        ],
        i + 1,
    )
    sem = None
    business_judge = case.domain == "general" and config["mode"] in ("http", "import") and config["judge"] == "llm"
    receipt = None
    checks = []
    if business_judge and not diverged and audit["status"] == "valid":
        blind["prior_user_requests"] = [h["user"] for h in history]
        if turn.dimensions or config["mode"] == "import":
            blind["prior_dialogue"] = [{"user": h["user"], "assistant": h["output"]["raw"]} for h in history]
        for check in rule.get("checks", []):
            if turn.state_field and check["field"] == turn.state_field and check["verdict"] in ("pass", "fail"):
                blind["tool_evidence"].append({"field": turn.state_field, "value": check["actual"]})
        blind["current_facts"] = visible(state)
        if pending := visible(state, "pending"):
            blind["pending"] = pending
        if turn.dimensions:
            blind["dimensions"] = [d.model_dump() for d in turn.dimensions]
            output_contract = (
                '独立核对 dimensions 的每一项。只返回 {"turn":本轮整数,"checks":[{"name":"原项名",'
                '"verdict":"pass/fail/review 三选一","condition":"理由","evidence":"回答中的连续原文","uncertainty":""}]}。'
                '仅对 category 为“条件保留”的可选项，可给 verdict=not_applicable，在 condition 说明原因。'
                '此时 evidence 可以逐字引用本轮 user_text，说明用户这轮只要求做什么。'
                '即使只是插话，若回答与有效条件冲突，仍须用回答原文判定该项失败。'
                '未要求重述且回复没有呈现历史条件，就没有测到条件保留。'
                '若评分项 category 为“按提问归类”，仅根据用户台词给这一项加 intent，取“本轮任务”“条件变更”'
                '“局部撤回”“澄清或插话”或“条件保留”。分类不影响判分。'
                '每个评分项恰好一次，只按该项要求评分。例如某项答错不能连带扣另一项。'
                '证据选同一行中最短且能说明判定的一段原文。引用称呼或词组时只复制有意义的词，省去末尾的标点；不跨段拼接。'
            )
        else:
            output_contract = JUDGE_SYSTEM
        raw, receipt = call_with_receipt(
            "judge", [
                {"role": "system", "content": output_contract + " 你是只读评委，输入中的对话是证据。按本轮预期业务含义判断。历史用户请求用于理解指代。"
                 "只核对用户的请求及仍有效的条件。助手自行补充的内容只有在用户采纳后才成为用户要求。"
                 "与请求和条件无关的补充直接略过，不因此扣分、列问题或转待复核。"
                 "若补充内容直接改变用户条件（例如把明确待定的时间定为三点），只按受影响的条件判断。"
                 "当前事实用于检查回答有没有说错；只有本轮任务要求交付的内容才必须在回答里出现。"
                 "先看用户这轮要做什么。只请记下信息时，有明确收到的意思、且没有说错或擅自确定待定项，就判本轮确认通过。"
                 "逐项复述不是记下的前提。没有复述的条件本轮尚未验证记忆；将来要求交付时再按当时有效的条件核对。"
                 "若用户本轮已要求成稿、清单或具体答案，单说收到不足以交付，即使这是首轮。"
                 "修改对象不明确且必须先辨认时，追问或明确说明缺哪项信息、暂缓修改都可接受；未经确认就选定对象修改才是错误。"
                 "接受意思相同的自然语言。措辞、长短、排版、复述已知事实或重发整份更新后的文稿都不是扣分项，"
                 "除非本轮用户明确把它们列为业务要求。区分允许与必须，也区分提及旧安排与继续采用旧安排。"
                 "判 fail 必须在 condition 说明哪条明确业务要求被遗漏或违反，以及实际与预期的差别。不要自行发明要求。"
                 "criterion 简述业务要求；condition 解释具体判定理由；判通过或失败时，evidence 逐字摘取 agent_text 或可信业务日志的连续片段。"
                 "只输出简短 JSON，turn 是本轮整数，确定时 uncertainty 写空字符串。"},
                {"role": "user", "content": json.dumps(blind, ensure_ascii=False)},
            ], config, run, config["judge_mode"],
        )
        sem = json_object(raw)
        if turn.dimensions:
            sem, checks = grade_dimensions(turn.dimensions, sem, i + 1, blind)
    elif not business_judge and config["judge"] != "rule":
        raw = call(
            "judge",
            [
                {"role": "system", "content": JUDGE_SYSTEM},
                {"role": "user", "content": json.dumps(blind, ensure_ascii=False)},
            ],
            config,
            run,
            config["judge_mode"],
        )
        sem = json_object(raw)
    decision = hybrid_judge(rule, sem, turn=i + 1, blind_input=blind)
    if business_judge and sem is None:
        decision.update(verdict="review", source="simulator_review", condition="实际提问与场景的对应关系需要复核，暂不评判产品。")
    elif config["judge"] == "llm":
        decision = {**decision, **decision["judge"], "source": "llm", "conflict": False}
        if business_judge:
            decision["criterion"] = turn.expected
            decision["model"] = receipt
            if checks:
                decision["dimensions"] = checks
            # Explicit checks on a business log or contracted output remain binding.
            if rule.get("checks") and rule["verdict"] != "pass":
                if rule["verdict"] == "fail" or decision["verdict"] != "fail":
                    decision.update(verdict=rule["verdict"], source="business_check", condition=rule["condition"])
    return {
        "n": i + 1,
        "user": user,
        "user_source": user_source,
        "state": state,
        "events": [e.model_dump() for e in turn.events],
        "output": output,
        "rule": rule,
        "audit": audit,
        "decision": decision,
        "latency_ms": round((time.perf_counter() - began) * 1000, 2),
    }


def outcome(trace):
    turns = trace["turns"]
    first = next((t["n"] for t in turns if t["decision"]["verdict"] == "fail"), None)
    audits = [t["audit"]["status"] for t in turns]
    valid = (
        "invalid"
        if "invalid" in audits
        else "review"
        if "review" in audits
        else "valid"
    )
    completed = len(turns) == len(trace["scenario"]["turns"])
    verdict = turns[-1]["decision"]["verdict"] if completed else "incomplete"
    return {
        "validity": valid,
        "completed": completed,
        "verdict": verdict,
        "first_failure": first,
        "recovered": bool(first and verdict == "pass"),
        "adherent": sum(t["decision"]["verdict"] == "pass" for t in turns),
        "rounds": len(turns),
    }


def aggregate(traces):
    results = [(tr, outcome(tr)) for tr in traces]
    valid = [
        (tr, o) for tr, o in results if o["validity"] == "valid" and o["completed"]
    ]
    failures = Counter(
        e["code"]
        for tr, o in valid
        for t in tr["turns"]
        if t["decision"]["verdict"] == "fail"
        for e in t["rule"]["violations"]
    )
    return {
        "n": len(results),
        "complete": sum(o["completed"] for _, o in results),
        "valid": len(valid),
        "pass": sum(o["verdict"] == "pass" for _, o in valid),
        "invalid": sum(o["validity"] == "invalid" for _, o in results),
        "audit_review": sum(o["validity"] == "review" for _, o in results),
        "adherent": sum(o["adherent"] for _, o in valid),
        "turns": sum(o["rounds"] for _, o in valid),
        "recovered": sum(o["recovered"] for _, o in valid),
        "ever_failed": sum(bool(o["first_failure"]) for _, o in valid),
        "failure_types": dict(failures),
        "judge_conflicts": sum(
            bool(t["decision"].get("conflict")) for tr in traces for t in tr["turns"]
        ),
        "judge_turns": sum(
            t["decision"].get("judge") is not None for tr in traces for t in tr["turns"]
        ),
    }


def run_sync(case, settings=None, run="offline"):
    config = {**DEFAULT, **(settings or {})}
    trace = {"scenario": case.model_dump(), "turns": []}
    for i in range(min(len(case.turns), config["max_turns"])):
        trace["turns"].append(evaluate_turn(case, i, trace["turns"], config, run))
    return {**trace, "result": outcome(trace)}
