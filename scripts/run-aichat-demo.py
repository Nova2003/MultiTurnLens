"""使用自己的配置运行 AIChat，也可以明确选择本地千问示例。"""

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "runtime/aichat"
ARCHIVE = DIR / "verified-source.tgz"
RELEASE = "https://github.com/sigoden/aichat/releases/download/v0.30.0/aichat-v0.30.0-aarch64-apple-darwin.tar.gz"
DIGEST = "680d36ed7f7ba8a2c2490a099df26c9da54495903c27956109a89c87eeb9edb3"


def install_binary():
    import platform

    installed = shutil.which("aichat")
    if installed:
        return Path(installed)

    if (platform.system(), platform.machine()) != ("Darwin", "arm64"):
        raise SystemExit(
            "此演示启动器使用 macOS Apple 芯片版 AIChat。其他平台可在 Agent 接入中填写自己的服务地址。"
        )
    DIR.mkdir(exist_ok=True, parents=True)
    if (
        not ARCHIVE.is_file()
        or hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != DIGEST
    ):
        temp = DIR / "release.download"
        subprocess.run(
            [
                "curl",
                "-fL",
                "--retry",
                "2",
                "--max-time",
                "300",
                RELEASE,
                "-o",
                str(temp),
            ],
            check=True,
        )
        if hashlib.sha256(temp.read_bytes()).hexdigest() != DIGEST:
            raise SystemExit("AIChat 发行文件校验失败")
        os.replace(temp, ARCHIVE)
    binary = DIR / "aichat"
    with tarfile.open(ARCHIVE, "r:gz") as archive:
        member = next(
            m
            for m in archive.getmembers()
            if m.isfile() and Path(m.name).name == "aichat"
        )
        binary.write_bytes(archive.extractfile(member).read())
    binary.chmod(0o755)
    return binary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--config-dir", type=Path, help="使用已有 AIChat config.yaml 所在的文件夹"
    )
    mode.add_argument(
        "--local-qwen", action="store_true", help="运行明确指定本地千问的示例"
    )
    mode.add_argument("--install-only", action="store_true", help="为工作台安装 AIChat")
    parser.add_argument("--port", type=int, default=8773)
    opts = parser.parse_args()
    if opts.config_dir and not (opts.config_dir / "config.yaml").is_file():
        parser.error("配置文件夹中找不到 config.yaml")
    binary = install_binary()
    if opts.install_only:
        return
    command = [str(binary), "--serve", f"127.0.0.1:{opts.port}"]
    if opts.config_dir:
        subprocess.run(
            command,
            env={**os.environ, "AICHAT_CONFIG_DIR": str(opts.config_dir.resolve())},
            check=True,
        )
        return
    sys.path.insert(0, str(ROOT))
    from adapters.querychat import MODEL, model_endpoint

    with (
        model_endpoint() as endpoint,
        tempfile.TemporaryDirectory(prefix="aichat-qwen-") as example_dir,
    ):
        (Path(example_dir) / "config.yaml").write_text(
            f"model: local:{MODEL}\nsave: false\ntemperature: 0\nclients:\n"
            f"  - type: openai-compatible\n    name: local\n    api_base: {endpoint}\n"
            f"    models:\n      - name: {MODEL}\n        max_input_tokens: 16384\n"
            "    patch:\n      chat_completions:\n        '.*':\n          body:\n            max_tokens: 200\n"
        )
        env = {
            **os.environ,
            "AICHAT_CONFIG_DIR": example_dir,
            "LOCAL_API_KEY": "local-only",
        }
        subprocess.run(command, env=env, check=True)


if __name__ == "__main__":
    main()
