"""Create the independent environment for the frozen upstream airline toolkit."""
from pathlib import Path
import os
import subprocess
import sys
import venv

ROOT = Path(__file__).resolve().parent


def main():
    if sys.version_info < (3, 13):
        raise SystemExit("The selected upstream release requires Python 3.13+.")
    env = ROOT / ".tau-venv"
    python = env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        venv.EnvBuilder(with_pip=True, symlinks=os.name != "nt").create(env)
    subprocess.run([str(python), "-m", "pip", "install", "--disable-pip-version-check",
                    "-r", str(ROOT / "tau2_airline" / "requirements.lock")], check=True)
    subprocess.run([str(python), "-m", "pip", "check"], check=True)
    print("τ² airline environment is ready.")


if __name__ == "__main__":
    main()
