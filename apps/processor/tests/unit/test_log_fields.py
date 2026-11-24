"""Every `extra=` dict in the processor avoids LogRecord's own attributes, which logging refuses at runtime."""

from __future__ import annotations

import ast
import logging
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "src" / "trend_processor"
# `makeRecord` raises KeyError for these keys (plus `message` and `asctime`, set while formatting).
RESERVED = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}


class LogFieldTests(unittest.TestCase):
    """Guards the structured log fields added to the processing steps."""

    def test_extra_keys_are_not_reserved(self) -> None:
        """Scan every literal `extra={...}` key in the sources."""

        clashes = []
        for path in SOURCE.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                for keyword in node.keywords:
                    if keyword.arg == "extra" and isinstance(keyword.value, ast.Dict):
                        for key in keyword.value.keys:
                            if isinstance(key, ast.Constant) and key.value in RESERVED:
                                clashes.append(f"{path.relative_to(SOURCE)}:{key.lineno} {key.value}")
        self.assertEqual(clashes, [])


if __name__ == "__main__":
    unittest.main()
