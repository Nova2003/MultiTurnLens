"""Import bridge for previously installed adapters and research scripts."""
from importlib import import_module
import sys

for _name in ("storage", "intent", "audit", "engine", "batch", "fault", "provenance", "regression"):
    _module = import_module(f"multiturnlens_core.{_name}")
    globals()[_name] = _module
    sys.modules[f"{__name__}.{_name}"] = _module
