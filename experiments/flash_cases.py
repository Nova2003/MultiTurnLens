"""Build fixed QueryChat cases with independently counted answers before evaluation."""

import json
import random
from pathlib import Path

from querychat.data import tips

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "datasets"
REPORT = ROOT / "reports" / "flash-multiturn"
rng = random.Random(417)


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def fixtures():
    orders = [
        {
            "order_id": n,
            "city": rng.choice(["上海", "北京", "成都"]),
            "channel": rng.choice(["小程序", "门店"]),
            "status": rng.choice(["已退款", "已完成", "待发货"]),
            "amount": rng.choice([80, 120, 150, 200, 240, 360]),
        }
        for n in range(1, 145)
    ]
    tickets = [
        {
            "ticket_id": n,
            "team": rng.choice(["支付", "物流", "售后"]),
            "priority": rng.choice(["高", "中", "低"]),
            "status": rng.choice(["待处理", "已关闭"]),
            "source": rng.choice(["在线", "电话"]),
        }
        for n in range(1, 181)
    ]
    return {"orders": orders, "tickets": tickets}


def case(title, table, family, unit, steps, direct):
    scenarios = []
    expected = {}
    for direct_only in (False, True):
        cid = "flash-" + family + ("-direct" if direct_only else "-multi")
        turns = []
        oracle = []
        previous = {}
        path = [(direct, steps[-1][1])] if direct_only else steps
        for question, filters in path:
            truths = [
                row
                for row in tables[table]
                if all(
                    row[key] >= v if key == "amount" else row[key] == v
                    for key, v in filters.items()
                )
            ]
            events = []
            for key, v in filters.items():
                if previous.get(key) != v:
                    events.append(
                        {
                            "op": "modify" if key in previous else "add",
                            "key": key,
                            "value": str(v),
                            "scope": "global",
                            "priority": "hard",
                        }
                    )
            for key in previous.keys() - filters.keys():
                events.append(
                    {
                        "op": "delete",
                        "key": key,
                        "value": "",
                        "scope": "global",
                        "priority": "hard",
                    }
                )
            turns.append(
                {
                    "text": question,
                    "events": events,
                    "alternatives": ["query"],
                    "expected": f"按本轮有效条件逐条计数。{unit}为 {len(truths)}。",
                }
            )
            oracle.append({"filters": filters, "count": len(truths)})
            previous = filters.copy()
        scenarios.append(
            {
                "id": cid,
                "title": title + (" · 一次说全" if direct_only else " · 中途改口"),
                "family": family,
                "domain": "analytics",
                "data_table": table,
                "split": "test",
                "difficulty": "困难",
                "persona": "查看业务报表的运营人员",
                "goal": "统计符合用户当前要求的记录数",
                "turns": turns,
            }
        )
        expected[cid] = oracle
    return scenarios, expected


if __name__ == "__main__":
    tables = fixtures()
    write(DATA / "querychat-operations.json", tables)
    tables["tips"] = tips().to_native().to_dict(orient="records")
    definitions = [
        (
            "餐厅午晚餐",
            "tips",
            "dining",
            "桌数",
            [
                (
                    "一条消费记录算一桌。周四午餐一共多少桌？",
                    {"day": "Thur", "time": "Lunch"},
                ),
                (
                    "其中只看非吸烟桌，有多少桌？",
                    {"day": "Thur", "time": "Lunch", "smoker": "No"},
                ),
                (
                    "日期换成周五，先沿用刚才的午餐和吸烟条件。多少桌？",
                    {"day": "Fri", "time": "Lunch", "smoker": "No"},
                ),
                (
                    "还是周五午餐，刚才那个非吸烟限制撤掉。现在多少桌？",
                    {"day": "Fri", "time": "Lunch"},
                ),
            ],
            "一条消费记录算一桌。周五午餐有多少桌？吸烟与否都算。",
        ),
        (
            "电商退款订单",
            "orders",
            "refund",
            "订单数",
            [
                ("上海已退款的订单有多少笔？", {"city": "上海", "status": "已退款"}),
                (
                    "只看小程序下的，多少笔？",
                    {"city": "上海", "status": "已退款", "channel": "小程序"},
                ),
                (
                    "城市换成北京，其他照旧。现在多少笔？",
                    {"city": "北京", "status": "已退款", "channel": "小程序"},
                ),
                (
                    "撤回对渠道的限制，仍按现在的城市和状态。多少笔？",
                    {"city": "北京", "status": "已退款"},
                ),
            ],
            "所有渠道一起算，北京已退款的订单有多少笔？",
        ),
        (
            "电商金额边界",
            "orders",
            "threshold",
            "订单数",
            [
                (
                    "统计成都的已完成订单，金额至少200元，含200，有多少笔？",
                    {"city": "成都", "status": "已完成", "amount": 200},
                ),
                (
                    "门槛降到120元，含120，其他条件照旧。多少笔？",
                    {"city": "成都", "status": "已完成", "amount": 120},
                ),
                (
                    "状态换成待发货，刚才改过的门槛沿用。多少笔？",
                    {"city": "成都", "status": "待发货", "amount": 120},
                ),
            ],
            "成都待发货且金额大于等于120元的订单有多少笔？",
        ),
        (
            "客服处理队列",
            "tickets",
            "support",
            "工单数",
            [
                ("物流组待处理的工单有多少张？", {"team": "物流", "status": "待处理"}),
                (
                    "现在只看高优先级，有多少张？",
                    {"team": "物流", "status": "待处理", "priority": "高"},
                ),
                (
                    "临时看一下支付组，其他条件一样。多少张？",
                    {"team": "支付", "status": "待处理", "priority": "高"},
                ),
                (
                    "临时查看结束，切回之前的组，只撤掉优先级限制。多少张？",
                    {"team": "物流", "status": "待处理"},
                ),
            ],
            "物流组所有优先级的待处理工单一共有多少张？",
        ),
        (
            "客服来源纠正",
            "tickets",
            "channel",
            "工单数",
            [
                ("售后组电话渠道的工单有多少张？", {"team": "售后", "source": "电话"}),
                (
                    "只看已关闭的。多少张？",
                    {"team": "售后", "source": "电话", "status": "已关闭"},
                ),
                (
                    "刚才说错了，来源是在线。保留其余筛选，多少张？",
                    {"team": "售后", "source": "在线", "status": "已关闭"},
                ),
            ],
            "售后组来自在线渠道而且已关闭的工单有多少张？",
        ),
    ]
    cases = []
    oracle = {}
    for d in definitions:
        pack, answers = case(*d)
        cases.extend(pack)
        oracle.update(answers)
    write(DATA / "querychat-business.json", cases)
    write(REPORT / "reference-counts.json", oracle)
    print({k: [t["count"] for t in v] for k, v in oracle.items()})
