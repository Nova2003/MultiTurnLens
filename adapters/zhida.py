"""Exercise the existing Zhida API in process with an isolated, empty course library."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

# Explicitly copy only these modules. Source accounts, keys, corpus, ledgers and chats
# are outside the fixture. The upstream source directory is never the worker cwd.
MODULES = (
    "server", "billing", "equations", "alkanes", "catalog", "exercise_figures", "exercise_teaching",
    "functional_groups", "materials", "materials_layout", "materials_parse", "question_files",
    "retrieval", "store", "structures", "subquestions", "tutor", "vectors",
)


def run_zhida(questions: list[str], checkout: Path | None = None) -> dict:
    from multiturnlens_core.storage import workspace_env

    if not 1 <= len(questions) <= 20 or not all(isinstance(q, str) and 0 < len(q) <= 3000 for q in questions):
        raise ValueError("请提供 1–20 条合成问题，每条最多 3000 字。")
    source = checkout or Path(workspace_env("MULTITURNLENS_ZHIDA_DIR") or Path(__file__).resolve().parents[2] / "zhida-chem")
    python = source / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        raise RuntimeError("未找到知答项目的 Python 环境。")
    with tempfile.TemporaryDirectory(prefix="multiturnlens-zhida-") as name:
        workspace = Path(name)
        for mod in MODULES:
            path = source / f"{mod}.py"
            if path.is_file():
                shutil.copyfile(path, workspace / path.name)
        (workspace / "scripts").mkdir()
        shutil.copyfile(source / "scripts/model.py", workspace / "scripts/model.py")
        shutil.copyfile(source / "catalog.json", workspace / "catalog.json")
        (workspace / "dist/web").mkdir(parents=True)
        result = subprocess.run(
            [str(python), "-I", "-B", str(Path(__file__).resolve()), "--worker"],
            input=json.dumps(questions), capture_output=True, encoding="utf-8",
            cwd=workspace, timeout=50, env={"APP_ENV": "production", "ZHIDA_DATA_DIR": str(workspace / "data"),
                "PRODUCTION_LIFETIME_CAP_CNY": "0", "LANG":"en_US.UTF-8"}
        )
        if result.returncode:
            raise RuntimeError("知答离线测试子进程失败，请核对项目版本与依赖。")
        raw = json.loads(result.stdout)
        digest = hashlib.sha256()
        for path in sorted([*workspace.glob("*.py"),workspace / "scripts/model.py",workspace / "catalog.json"]):
            digest.update(path.name.encode() + b"\0" + path.read_bytes())
        return {**raw, "source_sha256": digest.hexdigest()}


def _worker():
    from secrets import token_urlsafe

    def prohibit_outbound(event, args):
        if event in {"socket.connect", "socket.getaddrinfo"}:
            raise PermissionError("Offline test disables network access")

    sys.addaudithook(prohibit_outbound)
    sys.path.insert(0, str(Path.cwd()))
    from fastapi.testclient import TestClient
    from server import app

    transcript = []
    with TestClient(app, base_url="https://testserver") as client:
        health = client.get("/api/health")
        health.raise_for_status()
        client.post("/api/register", json={"username":"multiturnlens_fixture","password":token_urlsafe(24)}).raise_for_status()
        thread_id = None
        for question in json.load(sys.stdin):
            item = {"question":question}
            if thread_id:
                item["thread_id"] = thread_id
            reply = client.post("/api/ask", json=item)
            reply.raise_for_status()
            response = reply.json()
            thread_id = response["thread_id"]
            transcript.append({"user":question, "assistant":response["text"], "status":response["status"],
                               "evidence":response["evidence"], "thread_id":thread_id})
    print(json.dumps({"adapter":"zhida_local_asgi", "fixture":"合成问题 · 空资料库", "turns":transcript,
                      "health":health.json(),"api_calls":0, "cost_cny":0}, ensure_ascii=False))


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    _worker()
