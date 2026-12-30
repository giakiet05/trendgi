"""Measure the peak memory of one step through the Linux process counters."""

from __future__ import annotations

from pathlib import Path

CLEAR_REFS = Path("/proc/self/clear_refs")
STATUS = Path("/proc/self/status")
# Written to `clear_refs`, this value resets the peak resident size of the process.
RESET_PEAK = "5"


def reset_peak_memory() -> bool:
    """Forget the peak resident size reached so far.

    Returns:
        True when the peak was reset; False on a system that does not allow it.
    """

    try:
        CLEAR_REFS.write_text(RESET_PEAK)
    except OSError:
        return False
    return True


def peak_memory_mb() -> int | None:
    """Return the peak resident size of this process since the last reset; the Spark JVM is not part of it.

    Returns:
        Mebibytes, or None when the system does not report it.
    """

    try:
        for line in STATUS.read_text().splitlines():
            if line.startswith("VmHWM:"):
                return int(line.split()[1]) // 1024
    except OSError:
        return None
    return None
