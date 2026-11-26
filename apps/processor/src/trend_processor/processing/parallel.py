"""Run slow calls (LLM requests) on a small thread pool while the caller handles results in input order."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from typing import TypeVar

T = TypeVar("T")
R = TypeVar("R")


def ordered_map(items: Iterable[T], call: Callable[[T], R], *, concurrency: int,
                before_submit: Callable[[], None] | None = None) -> Iterator[tuple[T, R]]:
    """Call `call` on each item with up to `concurrency` calls in flight and yield results in input order.

    The caller writes each result as it is yielded, so writes keep the order of a sequential loop and a
    failure leaves every earlier item written. Only the calls run on worker threads.

    Args:
        items: Inputs, consumed lazily.
        call: Function run on a worker thread; it must be thread-safe.
        concurrency: Maximum calls in flight; 1 runs them one by one.
        before_submit: Called on the caller's thread before each new call is started (cancellation check).

    Yields:
        `(item, result)` pairs in the order of `items`.

    Raises:
        Exception: The first error of `call` (raised when its item's turn comes) or of `before_submit`.
            Calls not started yet are dropped; calls already running are awaited first.
    """

    if concurrency < 1:
        raise ValueError("concurrency must be at least 1")
    pending: deque[tuple[T, Future[R]]] = deque()
    source = iter(items)
    executor = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="llm")
    try:
        exhausted = False
        while True:
            while not exhausted and len(pending) < concurrency:
                try:
                    item = next(source)
                except StopIteration:
                    exhausted = True
                    break
                if before_submit is not None:
                    before_submit()
                pending.append((item, executor.submit(call, item)))
            if not pending:
                return
            item, future = pending.popleft()
            yield item, future.result()
    finally:
        # On error or early close: start nothing new, but let running requests finish before returning.
        executor.shutdown(wait=True, cancel_futures=True)
