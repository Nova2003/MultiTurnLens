from multiturnlens_core.intent import Scenario, Turn, Event, signature, states, visible
from multiturnlens_core.engine import run_sync


def materialize(case, turns, suffix):
    return Scenario.model_validate(
        {
            **case.model_dump(),
            "id": case.id[:48] + "-" + suffix,
            "turns": [t.model_dump() for t in turns],
        }
    )


def controls(case):
    last = list(states(case))[-1]
    # Flatten only tasks whose final conditions can be expressed without a scope switch.
    if (
        last["scope"] != "trip"
        or last["goal"] != case.goal
        or last["status"] != "planning"
        or any(visible(last, k) for k in ("pending", "preferences", "facts"))
    ):
        return []
    turns = []
    for k, v in visible(last).items():
        unit = {"预算": "元", "人数": "人", "天数": "天"}.get(k, "")
        turns.append(
            Turn(
                text=f"{k}为{v}{unit}。",
                events=[Event(op="add", key=k, value=v)],
                required=[v],
            )
        )
    if not turns:
        return []
    single = Turn(
        text="".join(t.text for t in turns),
        events=[e for t in turns for e in t.events],
        required=[v for t in turns for v in t.required],
    )
    variants = [materialize(case, [single], "full"), materialize(case, turns, "shards")]
    return [v for v in variants if signature(list(states(v))[-1]) == signature(last)]


def failure(trace):
    t = trace["turns"][-1]
    if (
        any(row["audit"]["status"] != "valid" for row in trace["turns"])
        or t["decision"]["verdict"] != "fail"
    ):
        return None
    return sorted(
        (e["code"], e["key"], str(e["expected"]), str(e["observed"]))
        for e in t["rule"]["violations"]
    )


def references_resolve(case):
    """An edit must still have a referent and keep its stated direction."""
    previous = {}
    for turn in case.turns:
        for e in turn.events:
            key = (e.scope, e.key)
            if (
                e.op in ("modify", "tighten", "relax", "delete", "correct", "conflict")
                and key not in previous
            ):
                return False
            if e.op in ("tighten", "relax") and e.key == "预算":
                try:
                    delta = float(e.value) - float(previous[key])
                except (ValueError, TypeError):
                    return False
                if (e.op == "relax" and delta <= 0) or (
                    e.op == "tighten" and delta >= 0
                ):
                    return False
            if e.op == "delete":
                previous.pop(key, None)
            if e.op in ("add", "modify", "correct", "tighten", "relax"):
                previous[key] = e.value
    return True


def minimize(case, settings, run="minimize", expected_signature=None):
    mode = settings.get("mode", "mock")
    if (
        mode not in ("mock", "local")
        or settings.get("sim", "S0") != "S0"
        or settings.get("judge", "rule") != "rule"
    ):
        raise ValueError("自动删减需要本地目标、固定用户与规则评委")
    if mode == "local" and len(case.turns) > 8:
        return {
            "available": False,
            "reason": "本地模型自动删减限八轮；可在编辑器建立较短分支",
            "attempts": [],
        }
    original = run_sync(case, settings, run)
    sig = failure(original)
    if expected_signature is not None and sig != expected_signature:
        return {
            "available": False,
            "reason": "重放与原始记录的失败签名不一致",
            "attempts": [],
            "replay": original,
        }
    if not sig:
        return {
            "available": False,
            "reason": "末轮没有可复现的有效违规",
            "attempts": [],
            "replay": original,
        }
    repeats = 2 if mode == "local" else 1
    repeated = {**settings, "seed": settings.get("seed", 41) + 1}
    if repeats == 2:
        second = run_sync(case, repeated, run)
        if failure(second) != sig:
            return {
                "available": False,
                "reason": "两次重放的违规签名不一致",
                "attempts": [],
                "replays": [original, second],
            }
    goal = signature(list(states(case))[-1])
    current = case
    attempts = []
    changed = True
    while changed and len(current.turns) > 1:
        changed = False
        for i in range(len(current.turns) - 1):
            trial = materialize(
                case, current.turns[:i] + current.turns[i + 1 :], "short"
            )
            equal = signature(list(states(trial))[-1]) == goal
            referents = references_resolve(trial)
            evidence = run_sync(trial, settings, run) if equal and referents else None
            keep = bool(evidence and failure(evidence) == sig)
            signatures = [failure(evidence)] if evidence else []
            if keep and repeats == 2:
                signatures.append(failure(run_sync(trial, repeated, run)))
                keep = signatures[-1] == sig
            attempts.append(
                {
                    "removed": current.turns[i].text,
                    "terminal_equal": equal,
                    "references_resolve": referents,
                    "same_failure": keep,
                    "signatures": signatures,
                    "observed": failure(evidence) if evidence else None,
                }
            )
            if keep:
                current = trial
                changed = True
                break
    replay = run_sync(current, settings, run)
    if failure(replay) != sig:
        return {
            "available": False,
            "reason": "最终重放未能保留相同的失败签名",
            "attempts": attempts,
            "replay": replay,
        }
    return {
        "available": True,
        "repeats": repeats,
        "signature": sig,
        "before": len(case.turns),
        "after": len(current.turns),
        "scenario": current.model_dump(),
        "attempts": attempts,
        "replay": replay,
    }
