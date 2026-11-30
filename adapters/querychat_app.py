"""Start the standalone QueryChat UI with either local Qwen or DeepSeek Flash."""

import argparse
import webbrowser
from contextlib import nullcontext
from uuid import uuid4

import httpx

from adapters.querychat import MODEL, model_endpoint


def serve(deepseek, port, launch_browser=True):
    url = f"http://127.0.0.1:{port}/"
    with httpx.Client(trust_env=False, timeout=2) as client:
        try:
            page = client.get(url)
        except httpx.ConnectError:
            pass
        else:
            if "querychat_titanic" in page.text:
                webbrowser.open(url)
                return
            raise SystemExit(f"端口 {port} 已被其他服务占用。")

    from chatlas import ChatOpenAICompletions
    from querychat import QueryChat
    from querychat.data import titanic

    print(
        f"正在启动 QueryChat，稍后会打开 {url}。按 Control+C 可结束聊天服务。",
        flush=True,
    )
    with nullcontext() if deepseek else model_endpoint() as endpoint:
        if deepseek:
            from adapters.querychat_deepseek import deepseek_chat
            from multiturnlens_core.storage import init

            init()
            provider = deepseek_chat("deepseek-flash", "querychat-web-" + uuid4().hex)
            greeting = "你可以问我关于泰坦尼克号乘客的问题。本页使用 DeepSeek Flash，发送问题会调用付费 API。"
        else:
            provider = ChatOpenAICompletions(
                model=MODEL,
                base_url=endpoint,
                api_key="local-only",
                kwargs={"max_retries": 0},
            )
            greeting = "你可以问我关于泰坦尼克号乘客的问题。"
        try:
            provider.set_model_params(
                temperature=0, max_tokens=600, **({} if deepseek else {"seed": 41})
            )
            app = QueryChat(
                titanic().to_native(),
                "titanic",
                client=provider,
                tools="query",
                greeting=greeting,
            ).app()
            app.run(host="127.0.0.1", port=port, launch_browser=launch_browser)
        finally:
            provider.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--deepseek", action="store_true")
    args = parser.parse_args()
    serve(args.deepseek, 8768 if args.deepseek else 8767)
