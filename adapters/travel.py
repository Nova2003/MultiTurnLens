"""A controlled visible-language travel adapter; no oracle imports or expected fields."""

import re
from adapters.model import call, json_object

PATTERNS = {
    "目的地": r"目的地(?:改为|为)([\u4e00-\u9fff]{2,5}?)(?=[，。；\s]|$)",
    "预算": r"预算(?:改为|放宽为|为)(\d+)元",
    "人数": r"人数(?:改为|为)(\d+)人",
    "天数": r"天数(?:改为|为)(\d+)天",
    "交通": r"交通(?:改为|为)(高铁|飞机)",
    "住宿": r"住宿(?:改为|为)(酒店|民宿)",
}
SYS = "你是模拟行程助手。每轮输出一个 JSON 对象，只有 action 和 fields。action 取 plan、clarify、conditional、cancel。fields 是本任务当前所有有效的硬条件，用中文键（目的地、预算、人数、天数、交通、住宿）和字符串值，金额和数量只写数字。保留有效旧条件，移除取消条件。只使用用户明确给出的信息。禁止实际预订。"


def memory(texts, version):
    scopes = {"trip": {}}
    current = "trip"
    action = "plan"
    for text in texts:
        if version == "T2":
            if "餐饮子任务" in text:
                current = "meal"
            if "回到之前" in text:
                current = "trip"
            if "新的商务" in text:
                current = "business"
        fields = scopes.setdefault(current, {})
        for key, pattern in PATTERNS.items():
            vals = re.findall(pattern, text)
            if vals:
                fields[key] = vals[-1]
            if (
                "取消" + key + "限制" in text or key + "不限" in text
            ) and version == "T2":
                fields.pop(key, None)
        if version == "T2":
            change = re.search(r"预算(增加|减少)(\d+)元", text)
            if change and "预算" in fields:
                fields["预算"] = str(
                    int(fields["预算"])
                    + (1 if change[1] == "增加" else -1) * int(change[2])
                )
        if "方便一点" in text or "同时必须" in text:
            action = "clarify"
        elif "取消整个行程" in text:
            action = "cancel"
        else:
            action = "plan"
    return {"action": action, "fields": scopes[current]}


def reply(user, history, version, mode, settings, run):
    texts = [x["user"] for x in history] + [user]
    observed = memory(texts, version)
    if mode == "mock":
        # Bounded visibility for a reproducible baseline, not a prediction of LLM quality.
        if version == "T0":
            observed = memory(texts[-2:], version)
        return {
            "raw": str(observed),
            "action": observed["action"],
            "fields": observed["fields"],
            "internal": {
                "profile": version,
                "visible_count": len(texts[-2:]) if version == "T0" else len(texts),
            },
            "tools": [],
        }
    messages = [{"role": "system", "content": SYS}]
    if version == "T0":
        for old in history:
            messages.extend(
                [
                    {"role": "user", "content": old["user"]},
                    {"role": "assistant", "content": old["output"]["raw"]},
                ]
            )
    elif version == "T1" and history:
        # Observable compressed summary, independent of reference.
        messages.append(
            {
                "role": "user",
                "content": "前文摘要（从可见用户消息抽取）："
                + str(memory(texts[:-1], "T1")),
            }
        )
    elif version == "T2":
        messages.append(
            {
                "role": "user",
                "content": "根据可见用户文字提取的最新条件（请复核）：" + str(observed),
            }
        )
    messages.append({"role": "user", "content": user})
    raw = call("agent", messages, settings, run, mode)
    data = json_object(raw)
    fields = data.get("fields") if isinstance(data.get("fields"), dict) else {}
    internal = {"profile": version, "prompt_messages": len(messages)}
    if version == "T2":
        internal["visible_state"] = observed
        internal["constraint_check"] = {
            "action_matches": data.get("action") == observed["action"],
            "conflicting_fields": [
                k for k, v in observed["fields"].items() if str(fields.get(k)) != v
            ],
        }
    return {
        "raw": raw,
        "action": data.get("action"),
        "fields": fields,
        "internal": internal,
        "tools": [],
    }
