"""QueryChat's OpenAI-compatible client with MultiTurnLens per-request accounting."""

import json
from contextlib import contextmanager

from chatlas import Chat
from chatlas._provider_openai_completions import OpenAICompletionsProvider
from openai import APIError

from adapters.model import (
    BudgetStop,
    ModelError,
    cap,
    charge_for,
    config,
    prices,
    reserve,
    setting,
)
from multiturnlens_core.storage import db, dump


class DeepSeekProvider(OpenAICompletionsProvider):
    def __init__(self, model, run, budget):
        self.endpoint = config("agent", "api")[0]
        self.run = run
        self.budget = budget
        # Authentication is supplied per request so a saved/rotated key is read immediately.
        super().__init__(
            model=model,
            base_url=self.endpoint,
            api_key="per-request",
            name="DeepSeek",
            kwargs={"max_retries": 0, "timeout": 90},
        )

    @contextmanager
    def request(self, options):
        key = setting("DEEPSEEK_API_KEY")
        if not key:
            raise ModelError("请在 MultiTurnLens 的 .env 中填写 DEEPSEEK_API_KEY。")
        if config("agent", "api")[0] != self.endpoint:
            raise ModelError("模型地址已更改，请重新打开 DeepSeek 聊天服务或测试任务。")
        authorized = cap()
        if authorized is not None and authorized <= 0:
            raise BudgetStop("请在 .env 中设置你愿意使用的总额度 MULTITURNLENS_TOTAL_CNY。")
        payload = self._chat_perform_args(**options)
        payload.pop("seed", None)
        payload.pop("extra_headers", None)
        if self.endpoint == "https://api.deepseek.com":
            payload["extra_body"] = {"thinking": {"type": "disabled"}}
        payload.setdefault("max_tokens", 600)
        rates = prices(self.model, "api")
        bound = (
            len(json.dumps(payload, ensure_ascii=False).encode())
            + 128 * len(payload["messages"])
            + 1024
        )
        amount = (bound * rates[0] + payload["max_tokens"] * rates[2]) / 1e6
        entry = reserve(
            self.run,
            "agent",
            self.model,
            self.budget if self.budget is not None else authorized,
            amount,
            payload,
            False,
        )
        payload["extra_headers"] = {"Authorization": "Bearer " + key}

        def settle(response):
            if response.usage is None:
                return
            usage = response.usage.model_dump(exclude_none=True)
            with db() as conn:
                conn.execute(
                    "UPDATE ledger SET cost=?,usage=?,status='returned' WHERE id=?",
                    (charge_for(usage, rates), dump(usage), entry),
                )

        try:
            yield payload, settle
        except APIError as exc:
            status = getattr(exc, "status_code", None)
            if status in (400, 401, 402, 403, 404, 422, 429):
                with db() as conn:
                    conn.execute(
                        "UPDATE ledger SET cost=0,status='rejected' WHERE id=?",
                        (entry,),
                    )
            raise ModelError(f"DeepSeek 请求未完成（{status or '连接中断'}）") from None
        finally:
            # Interrupted/usage-less streams keep their reservation.
            with db() as conn:
                conn.execute(
                    "UPDATE ledger SET status='uncertain' WHERE id=? AND status='reserved'",
                    (entry,),
                )

    def chat_perform(self, **options):
        if options["stream"]:
            return self._stream(options)
        with self.request(options) as (payload, settle):
            response = self._client.chat.completions.create(**payload)
            settle(response)
            return response

    def _stream(self, options):
        with (
            self.request(options) as (payload, settle),
            self._client.chat.completions.create(**payload) as stream,
        ):
            for chunk in stream:
                settle(chunk)
                yield chunk

    async def chat_perform_async(self, **options):
        if options["stream"]:
            return self._stream_async(options)
        with self.request(options) as (payload, settle):
            response = await self._async_client.chat.completions.create(**payload)
            settle(response)
            return response

    async def _stream_async(self, options):
        with self.request(options) as (payload, settle):
            async with await self._async_client.chat.completions.create(
                **payload
            ) as stream:
                async for chunk in stream:
                    settle(chunk)
                    yield chunk


def deepseek_chat(model, run, budget=None):
    return Chat(provider=DeepSeekProvider(model, run, budget))
