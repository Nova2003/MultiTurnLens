import hashlib
from pathlib import Path
from multiturnlens_core.storage import ROOT


def engine_digest():
    folders = ("multiturnlens_core", "adapters", "backend")
    sha = hashlib.sha256()
    for folder in folders:
        for p in sorted((ROOT / folder).glob("*.py")):
            sha.update(str(p.relative_to(ROOT)).encode())
            sha.update(p.read_bytes())
    return sha.hexdigest()
