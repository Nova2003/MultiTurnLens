"""Offline simulator adapter. Only the two declared airline branches are executable."""
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1] / "benchmarks"
INTERPRETER = ROOT / ".tau-venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
CASES = ("confirmed", "withdrawn")
POLICIES = ("respect_latest", "stale")


def available() -> bool:
    return INTERPRETER.is_file() and (ROOT / "tau2_airline" / "db.json.gz").is_file()


def _execute(args: list[str]) -> dict:
    if not available():
        raise RuntimeError("请先在 MultiTurnLens 目录执行 python3 benchmarks/setup_tau.py。")
    result = subprocess.run(
        [str(INTERPRETER), "-I", "-B", str(ROOT / "tau2_airline" / "worker.py"), *args],
        cwd=ROOT, env={"PYTHON_DOTENV_DISABLED": "1", "LANG": "en_US.UTF-8"},
        encoding="utf-8", capture_output=True, timeout=45, check=False
    )
    if result.returncode:
        raise RuntimeError(f"航空环境执行失败（{result.returncode}）。请运行适配器自检。")
    return json.loads(result.stdout)


def run_airline(case: str = "withdrawn", policy: str = "respect_latest") -> dict:
    if case not in CASES or policy not in POLICIES:
        raise ValueError("航空实验场景或策略无效")
    return _execute(["extension", case, policy])


def replay_reference() -> dict:
    """Replay only public task 1's reference read actions, without an LLM score."""
    return _execute(["reference"])
