"""One live data-analysis turn, executed by the isolated QueryChat Python environment."""

import json
import sys

from chatlas import ChatOpenAICompletions, Turn
from querychat import QueryChat
from querychat.data import tips, titanic
from multiturnlens_core.storage import ROOT

from adapters.model import BudgetStop
from adapters.querychat import MODEL


def answer(payload):
    remote = payload.get("model", MODEL) != MODEL
    if remote:
        from adapters.querychat_deepseek import deepseek_chat

        provider = deepseek_chat(payload["model"], payload["run"], payload["budget"])
    else:
        provider = ChatOpenAICompletions(
            model=MODEL,
            base_url=payload["url"],
            api_key="local-only",
            kwargs={"max_retries": 0},
        )
    table = payload.get("data_table", "titanic")
    if table in ("titanic", "tips"):
        frame = {"titanic": titanic, "tips": tips}[table]().to_native()
    else:
        import pandas as pd

        records = json.loads(
            (ROOT / "datasets" / "querychat-operations.json").read_text()
        )
        frame = pd.DataFrame(records[table])
    chat = QueryChat(frame, table, client=provider, tools="query").client()
    calls = {}
    try:
        previous = [Turn.model_validate(t) for t in payload["history"]]
        chat.set_turns(previous)
        chat.set_model_params(
            temperature=0,
            max_tokens=payload["max_output"],
            **({} if remote else {"seed": payload["seed"]}),
        )

        def requested(request):
            if len(calls) >= 12:
                raise ValueError("本轮超过 12 次工具调用")
            calls[request.id] = {
                "id": request.id,
                "name": request.name,
                "arguments": request.arguments,
            }

        def received(result):
            row = calls[result.request.id]
            row["result"] = result.value
            if result.error:
                row["error"] = str(result.error)

        chat.on_tool_request(requested)
        chat.on_tool_result(received)
        raw = chat.chat(payload["user"], stream=False, echo="none").get_content()
        if not raw.strip():
            raise ValueError("QueryChat 未返回回复正文")
        new_turns = chat.get_turns()[len(previous) :]
        return {
            "raw": raw,
            "action": None,
            "fields": {},
            "tools": list(calls.values()),
            "internal": {
                "chat_turns": [
                    t.model_dump(mode="json", exclude={"completion"}) for t in new_turns
                ]
            },
        }
    finally:
        chat.close()
        provider.close()


if __name__ == "__main__":
    try:
        print(json.dumps(answer(json.load(sys.stdin)), ensure_ascii=False))
    except BudgetStop as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(3)
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
