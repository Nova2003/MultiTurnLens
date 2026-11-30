"""Start and stop one Mac-hosted guest workbench with a reserved zrok address."""
import fcntl
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
CLIENT = shutil.which("zrok2") or str(Path.home() / ".local/bin/zrok2")


def reserve_name(name):
    if not re.fullmatch(r"[a-z][a-z0-9-]{1,50}[a-z0-9]", name):
        raise SystemExit("网址名称需以字母开头，只包含小写字母、数字和中间的连字符（3–52 位）。")
    if not Path(CLIENT).is_file():
        raise SystemExit("请先安装官方 zrok2 客户端。")
    cmd = [CLIENT, "list", "names", "-n", "public", "--json"]

    def names():
        result = subprocess.run(cmd, capture_output=True, timeout=30)
        if result.returncode:
            raise SystemExit("无法读取 zrok 账号。首次使用请双击 zrok-enable.command 绑定本机，并检查网络。")
        return json.loads(result.stdout) or []

    def find(rows):
        return next((r for r in rows if r.get("name") == name and r.get("reserved")), None)

    owned = find(names())
    if not owned:
        subprocess.run([CLIENT, "create", "name", name, "-n", "public"], timeout=30)
        owned = find(names())
        if not owned:
            raise SystemExit("固定名称未能预留，请检查 zrok 的提示。")
    return "https://" + name + "." + owned["namespaceName"]


def stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def main():
    data = Path.home() / "Library/Application Support/MultiTurnLens/guest-site"
    data.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (data / "site.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("访客站已在另一个窗口运行。")
        saved = data / "public-name"
        name = os.environ.get("MULTITURNLENS_ZROK_NAME") or (saved.read_text().strip() if saved.exists() else "multiturnlens")
        origin = reserve_name(name)
        temp = data / "public-name.new"
        temp.write_text(name + "\n")
        temp.replace(saved)
        serve(origin, data, name)


def serve(origin, data, name):
    env = {**os.environ, "MULTITURNLENS_PUBLIC_ORIGIN": origin, "MULTITURNLENS_DATA_DIR": str(data)}
    # Hold the exact socket until the child inherits it. Never share an existing process.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        base = "http://127.0.0.1:" + str(sock.getsockname()[1])
        web = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.app:app", "--fd", str(sock.fileno()),
             "--workers", "1", "--no-access-log", "--no-proxy-headers", "--limit-concurrency", "32"],
            pass_fds=(sock.fileno(),), cwd=ROOT, env=env,
        )
    children = [web]
    try:
        http = build_opener(ProxyHandler({}))
        for _ in range(60):
            if web.poll() is not None:
                raise SystemExit("访客工作台启动失败。")
            try:
                with http.open(base + "/healthz", timeout=1) as response:
                    if json.load(response) == {"service": "multiturnlens-visitor", "origin": origin}:
                        break
            except (URLError, TimeoutError):
                pass
            time.sleep(0.15)
        else:
            raise SystemExit("访客工作台尚未就绪。")
        print("访客网址（通道连接后可用）：" + origin, flush=True)
        print("保持 Mac 联网。按 Ctrl+C 停止对外服务，网址和记录会保留。", flush=True)
        tunnel = subprocess.Popen([CLIENT, "share", "public", base, "--headless", "--force-local", "-n", "public:" + name])
        children.append(tunnel)
        children.append(subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(web.pid)]))
        while web.poll() is None and tunnel.poll() is None:
            time.sleep(0.5)
        if web.returncode not in (None, 0) or tunnel.returncode not in (None, 0):
            raise SystemExit("访客站连接已停止，请查看上方错误后重新启动。")
    finally:
        for child in reversed(children):
            stop(child)


if __name__ == "__main__":
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupted)
    signal.signal(signal.SIGHUP, interrupted)
    try:
        main()
    except KeyboardInterrupt:
        print("访客站已停止。")
