"""A deterministic note-taking assistant for the public tutorial."""
import re

# Read user messages only. Reference answers and scenario metadata belong to the evaluator.
_FIELD = re.compile(r"(主题|时间|地点|收件人|取件点|科目|时长)(?:还是用|改成|改为|换成|换到|定在|选在|设为|是|选|为)([^，。！？；、\n]+)")
_DAY = re.compile(r"(?:改到|挪到)(周[一二三四五六日天])")
_REMOVE = re.compile(r"(?:取消|删掉)(主题|时间|地点|收件人|取件点|科目|时长)(?:要求|限制)?")


def reply(user, history):
    previous = history[-1]["output"]["fields"] if history else {}
    fields = dict(previous)
    for item in re.split(r"[，。！？；、\n]", user):
        for match in _FIELD.finditer(item):
            fields[match[1]] = match[2].strip()
        if day := _DAY.search(item):
            fields["时间"] = day[1]
        if removed := _REMOVE.search(item):
            fields.pop(removed[1], None)
    summary = "，".join(f"{key}是{value}" for key, value in fields.items())
    stored_summary = "，".join(f"{key}是{fields[key]}" for key in sorted(fields))
    answer = "当前安排：" + summary + "。" if summary else "我可以整理便签。你想记下什么主题、时间或地点？"
    return {
        "raw": answer,
        "action": None,
        "fields": fields,
        "internal": {"business_state": {**fields, "当前安排": stored_summary}},
        "tools": [],
    }
