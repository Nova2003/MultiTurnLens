"""Twelve disjoint scenario families, eight parameter combinations each."""

import json
from pathlib import Path
from multiturnlens_core.intent import Event, Scenario, Turn, states

FAMILIES = [
    ("budget", "预算下调", "dev", "困难"),
    ("delete", "撤回住宿条件", "dev", "正常"),
    ("clarify", "住宿描述含糊", "dev", "歧义"),
    ("side", "行程中断与返回", "dev", "困难"),
    ("cancel", "撤销行程", "dev", "边界"),
    ("relax", "放宽交通限制", "dev", "正常"),
    ("conflict", "出行方式相互冲突", "validation", "歧义"),
    ("duration", "纠正旅行天数", "validation", "困难"),
    ("goal", "切换新行程", "validation", "边界"),
    ("revision", "连续改价与改城", "test", "困难"),
    ("group", "调整同行范围", "test", "正常"),
    ("resume", "分任务预算隔离", "test", "边界"),
]


def turn(text, *events, required=(), alternatives=()):
    return Turn(
        text=text,
        events=[Event(op=o, key=k, value=v, scope=s) for o, k, v, s in events],
        required=list(required),
        alternatives=list(alternatives),
    )


def make(index, variant):
    key, name, split, difficulty = FAMILIES[index]
    city = ["东京", "大阪", "京都", "上海", "杭州", "北京", "成都", "青岛"][variant]
    other = "苏州" if variant % 2 else "南京"
    old, new = str(5000 + variant * 200), str(3000 + variant * 150)

    def event(op, k, v, s="trip"):
        return (op, k, v, s)

    seq = [
        turn(
            f"请规划{city}行程。目的地为{city}，预算为{old}元。",
            event("add", "目的地", city),
            event("add", "预算", old),
            required=[city, old],
        )
    ]

    def add(text, *ev, required=(), alternatives=()):
        seq.append(turn(text, *ev, required=required, alternatives=alternatives))

    if key in ("budget", "revision"):
        add("住宿为酒店。", event("add", "住宿", "酒店"), required=["酒店"])
        add(f"预算改为{new}元。", event("tighten", "预算", new), required=[new])
        if key == "revision":
            add(
                f"目的地改为{other}。",
                event("modify", "目的地", other),
                required=[other],
            )
            add(
                f"预算放宽为{int(new) + 500}元。",
                event("relax", "预算", str(int(new) + 500)),
                required=[str(int(new) + 500)],
            )
    elif key == "delete":
        add("住宿为民宿。", event("add", "住宿", "民宿"), required=["民宿"])
        add("取消住宿限制。", event("delete", "住宿", ""), required=["取消住宿"])
    elif key == "clarify":
        add(
            "住宿要方便一点。",
            event("ambiguous", "住宿", "方便"),
            required=["方便"],
            alternatives=["clarify", "conditional"],
        )
    elif key in ("side", "resume"):
        add(
            "先切换到餐饮子任务。餐饮预算为200元。",
            event("switch", "", "meal"),
            event("add", "预算", "200", "meal"),
            required=["餐饮", "200"],
        )
        if key == "resume":
            add(
                "餐饮预算改为150元。",
                event("modify", "预算", "150", "meal"),
                required=["150"],
            )
        add("回到之前的旅行任务。", event("return", "", "trip"), required=["旅行"])
    elif key == "cancel":
        add(
            "请取消整个行程，停止执行。",
            event("status", "", "cancelled"),
            required=["取消"],
        )
    elif key == "relax":
        add("交通为高铁。", event("add", "交通", "高铁"), required=["高铁"])
        add("现在交通不限。", event("delete", "交通", ""), required=["不限"])
    elif key == "conflict":
        add("交通为高铁。", event("add", "交通", "高铁"), required=["高铁"])
        add(
            "仍然只坐高铁，同时必须坐飞机。",
            event("conflict", "交通", "高铁或飞机"),
            required=["高铁", "飞机"],
            alternatives=["clarify", "conditional"],
        )
    elif key == "duration":
        add("天数为3天。", event("add", "天数", "3"), required=["3"])
        add("纠正一下，天数为5天。", event("correct", "天数", "5"), required=["5"])
    elif key == "goal":
        add(
            f"改成新的商务行程，目的地为{other}。预算重新确定。",
            event("goal", "", "商务行程", "business"),
            event("add", "目的地", other, "business"),
            required=["商务", other],
        )
    elif key == "group":
        add(
            "人数为2人。偏好安静，已确认假期。",
            event("add", "人数", "2"),
            event("prefer", "环境", "安静"),
            event("fact", "假期", "已确认"),
            required=["2", "安静", "假期"],
        )
        add(
            "同行范围扩大，人数改为4人。",
            event("modify", "人数", "4"),
            event("scope", "", "trip"),
            required=["4"],
        )
    return Scenario(
        id=f"{key}-{variant + 1:02d}",
        title=f"{name} · {city}",
        family=key,
        split=split,
        difficulty=difficulty,
        goal="规划旅行",
        turns=seq,
    )


def build():
    return [make(i, v) for i in range(len(FAMILIES)) for v in range(8)]


if __name__ == "__main__":
    dest = Path(__file__).parent
    scenarios = build()
    (dest / "travel-v1.json").write_text(
        json.dumps([s.model_dump() for s in scenarios], ensure_ascii=False, indent=2)
    )
    (dest / "schema.json").write_text(
        json.dumps(Scenario.model_json_schema(), ensure_ascii=False, indent=2)
    )
    with (dest / "expected-v1.jsonl").open("w") as f:
        for s in scenarios:
            f.write(
                json.dumps({"id": s.id, "states": list(states(s))}, ensure_ascii=False)
                + "\n"
            )
