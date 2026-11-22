"""Generate bounded crawl pacing without disguising browser identity."""

import random
from typing import Callable

from playwright.sync_api import Page

from tiktok_scraper.timeouts import Deadline

DelaySampler = Callable[[float, float], float]


def random_between(minimum: float, maximum: float) -> float:
    """Return a process-local random value inside the inclusive configured interval."""

    return random.uniform(minimum, maximum)  # noqa: S311 - pacing jitter, not security


def sample_between(minimum: float, maximum: float, sampler: DelaySampler) -> float:
    """Sample one bounded value and reject an invalid injected random source."""

    value = sampler(minimum, maximum)
    if not minimum <= value <= maximum:
        raise ValueError("Pacing sampler returned a value outside its configured interval")
    return value


def wait_with_jitter(
    page: Page, budget: Deadline, minimum: float, maximum: float,
    sampler: DelaySampler = random_between,
) -> None:
    """Wait for one sampled interval while respecting the active crawl deadline."""

    if maximum:
        budget.wait(page, sample_between(minimum, maximum, sampler))
