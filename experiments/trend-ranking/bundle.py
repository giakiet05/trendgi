"""Print a script that runs a file inside the lab container with modules of this checkout.

The lab container holds an older processor. Sending this checkout's way of reading metrics and the tried formula along
leaves the container untouched.

Usage: python3 bundle.py export_activity.py | docker exec -i overhaul-processor-1 python - > /tmp/activity.json
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODULES = {
    "trend_processor.storage.observations": HERE.parents[1] / "apps/processor/src/trend_processor/storage/observations.py",
    "engagement": HERE / "engagement.py",
}


def bundle(script: Path) -> str:
    """Return Python source that installs the changed modules, then runs `script`."""

    lines = ["import importlib, sys, types"]
    for name, path in MODULES.items():
        parent, _, leaf = name.rpartition(".")
        lines += [
            f"module = types.ModuleType({name!r})",
            f"sys.modules[{name!r}] = module",
            f"exec(compile({path.read_text(encoding='utf-8')!r}, {path.name!r}, 'exec'), module.__dict__)",
        ]
        if parent:
            lines.append(f"setattr(importlib.import_module({parent!r}), {leaf!r}, module)")
    lines.append(f"exec(compile({script.read_text(encoding='utf-8')!r}, {script.name!r}, 'exec'), {{'__name__': '__main__'}})")
    return "\n".join(lines)


if __name__ == "__main__":
    print(bundle(HERE / sys.argv[1]))
