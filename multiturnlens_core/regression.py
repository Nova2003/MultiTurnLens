"""Pair by immutable case content; retain denominators and unmatched records."""

from collections import defaultdict, deque
import hashlib
import json
import statistics
from multiturnlens_core.engine import outcome


def identity(case):
    binary = json.dumps(
        {k: v for k, v in case.items() if k not in ("topic", "pressures")}, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode()
    return hashlib.sha256(binary).hexdigest()


def change(left, right, eligible):
    if not eligible:
        return "excluded"
    if "review" in (left, right):
        return "review"
    return {("fail", "pass"): "improved", ("pass", "fail"): "regressed"}.get((left, right), "same")


def compare(left, right):
    available = defaultdict(deque)
    for idx, tr in enumerate(right):
        available[identity(tr["scenario"])].append((idx, tr))
    pairs = []
    unmatched = []
    for left_idx, a in enumerate(left):
        case = a["scenario"]
        key = identity(case)
        if not available[key]:
            unmatched.append(case["id"])
            continue
        right_idx, b = available[key].popleft()
        ra, rb = outcome(a), outcome(b)
        eligible = all(r["validity"] == "valid" and r["completed"] for r in (ra, rb))
        right_turns = {t["n"]: t["decision"]["verdict"] for t in b["turns"]}
        rounds = []
        for turn in a["turns"]:
            n = turn["n"]
            if n in right_turns:
                p, q = turn["decision"]["verdict"], right_turns[n]
                rounds.append({"n": n, "left": p, "right": q, "change": change(p, q, eligible)})
        pairs.append(
            {
                "case": case["id"],
                "title": case["title"],
                "sha256": key,
                "left": ra,
                "right": rb,
                "eligible": eligible,
                "change": change(ra["verdict"], rb["verdict"], eligible),
                "left_idx": left_idx, "right_idx": right_idx, "rounds": rounds,
                "median_ms": [
                    statistics.median(t["latency_ms"] for t in tr["turns"])
                    if tr["turns"]
                    else None
                    for tr in (a, b)
                ],
            }
        )
    return {
        "pairs": pairs,
        "matched": len(pairs),
        "eligible": sum(p["eligible"] for p in pairs),
        "left_unmatched": unmatched,
        "right_unmatched": [
            tr["scenario"]["id"] for bucket in available.values() for _, tr in bucket
        ],
        "left_pass": sum(
            p["eligible"] and p["left"]["verdict"] == "pass" for p in pairs
        ),
        "right_pass": sum(
            p["eligible"] and p["right"]["verdict"] == "pass" for p in pairs
        ),
        "changes": {
            k: sum(p["change"] == k for p in pairs)
            for k in ("improved", "regressed", "same", "review", "excluded")
        },
    }
