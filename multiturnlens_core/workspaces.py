"""Anonymous hosted workspaces. Only a browser cookie holds the access token."""
import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from collections import deque
from contextvars import ContextVar
from pathlib import Path

current = ContextVar("visitor_workspace", default=None)
COOKIE = "__Host-mtl_workspace"
_lock = threading.Lock()
_recent = deque()


def origin():
    return os.environ.get("MULTITURNLENS_PUBLIC_ORIGIN", "").rstrip("/")


def root():
    return Path(os.environ["MULTITURNLENS_DATA_DIR"]).resolve() / "visitors"


def lookup(token):
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    folder = root() / hashlib.sha256(token.encode()).hexdigest()
    return folder if folder.is_dir() else None


def new_visitor():
    # Admission applies only to new cookies; returning visitors keep their workspace.
    with _lock:
        now = time.monotonic()
        while _recent and _recent[0] < now - 60:
            _recent.popleft()
        if len(_recent) >= 60:
            raise ValueError("新访客较多，请一分钟后再打开。")
        root().mkdir(parents=True, exist_ok=True, mode=0o700)
        if shutil.disk_usage(root()).free < 128 * 1024 * 1024:
            raise ValueError("站点存储空间不足，暂时无法创建工作区。")
        token = secrets.token_urlsafe(32)
        folder = root() / hashlib.sha256(token.encode()).hexdigest()
        folder.mkdir(mode=0o700)
        _recent.append(now)
        return token


def prepare():
    from multiturnlens_core.storage import init

    folder = current.get()
    marker = folder / "ready-with-example"
    if not marker.exists():
        with _lock:
            if not marker.exists():
                init()
                (folder / "ready").touch()
                marker.touch()


def model_file():
    from multiturnlens_core.storage import dbpath
    path = dbpath()
    return path.with_name("model-access.json") if origin() else path.with_suffix(".model-access.json")


def model_access():
    try:
        data = json.loads(model_file().read_text())
    except FileNotFoundError:
        return {}
    # First-release visitor profiles contained only a DeepSeek key and budget.
    return {"base": "https://api.deepseek.com", "model": "deepseek-flash", **data}


def save_model_access(profile):
    target = model_file()
    if profile is None:
        target.unlink(missing_ok=True)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=target.parent, delete=False) as temp:
        json.dump(profile, temp)
    os.replace(temp.name, target)
