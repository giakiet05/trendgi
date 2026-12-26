"""Print a script that runs a file with this checkout's processor modules inside the lab container.

The lab container holds an older processor. Sending the changed modules along keeps the measurement on the code under
review and leaves the container untouched.

Usage: python3 bundle.py export_activity.py | docker exec -i overhaul-processor-1 python - > /tmp/activity.json
"""

from __future__ import annotations

import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "apps/processor/src/trend_processor"
MODULES = ("processing/engagement.py", "storage/observations.py", "steps/trend_inputs.py")


def bundle(script: Path) -> str:
    """Return Python source that installs the changed modules, then runs `script`."""

    lines = ["import importlib, sys, types"]
    for path in MODULES:
        name = "trend_processor." + path.removesuffix(".py").replace("/", ".")
        parent, _, leaf = name.rpartition(".")
        lines += [
            f"module = types.ModuleType({name!r})",
            f"sys.modules[{name!r}] = module",
            f"exec(compile({(SOURCE / path).read_text(encoding='utf-8')!r}, {path!r}, 'exec'), module.__dict__)",
            f"setattr(importlib.import_module({parent!r}), {leaf!r}, module)",
        ]
    lines.append(f"exec(compile({script.read_text(encoding='utf-8')!r}, {script.name!r}, 'exec'), {{'__name__': '__main__'}})")
    return "\n".join(lines)


if __name__ == "__main__":
    print(bundle(Path(__file__).with_name(sys.argv[1])))
