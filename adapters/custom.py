"""Opt-in adapter for a trusted local Python package selected by the project owner."""

import importlib
from multiturnlens_core.storage import workspace_env
import re


def configured():
    spec = workspace_env("MULTITURNLENS_CUSTOM_ADAPTER", "")
    return (
        spec
        if re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9.]*:[a-zA-Z_][a-zA-Z_0-9]*", spec)
        else ""
    )


def reply(user, history):
    spec = configured()
    if not spec:
        raise ValueError("请先设置已审核的本地 MULTITURNLENS_CUSTOM_ADAPTER")
    module, name = spec.split(":")
    try:
        fn = getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError):
        raise ValueError("无法加载项目指定的本地适配器") from None
    answer = fn(
        user=user,
        history=[{"user": t["user"], "assistant": t["output"]["raw"]} for t in history],
    )
    if (
        not isinstance(answer, dict)
        or not isinstance(answer.get("raw"), str)
        or not isinstance(answer.get("fields"), dict)
    ):
        raise ValueError("本地适配器须返回 raw、action 与 fields")
    return {
        k: answer.get(k, v)
        for k, v in {
            "raw": "",
            "action": None,
            "fields": {},
            "internal": None,
            "tools": [],
        }.items()
    }


def demo(*, user, history):
    from adapters.travel import memory
    import json

    data = memory([row["user"] for row in history] + [user], "T2")
    return {**data, "raw": json.dumps(data, ensure_ascii=False), "tools": []}
