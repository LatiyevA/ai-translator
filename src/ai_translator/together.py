"""Work on the paragraphs of a long book on several processors at once."""

import multiprocessing
import os
import signal
import sys
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from contextlib import contextmanager
from contextvars import ContextVar
from typing import TypeVar

Result = TypeVar("Result")
Texts = tuple[str, str]

# Another process takes two seconds to start and to read its tables: a shorter book is ready before that pays off.
LEAST = 1500
_MOST_PROCESSES = 4
_PART = 200


def _leave_the_stop_to_the_first() -> None:
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def _of_part(work: Callable[[str, str], Result], part: Sequence[Texts]) -> list[Result]:
    return [work(one, other) for one, other in part]


class Stopped(Exception):
    """The person does not want to wait for the rest."""


# Told how many paragraphs of how many are ready; it raises ``Stopped`` to end the work. Each thread has its own.
_watcher: ContextVar[Callable[[int, int], None] | None] = ContextVar("watcher", default=None)


@contextmanager
def watched(tell: Callable[[int, int], None]) -> Iterator[None]:
    """Tell of the long work inside while it goes on."""
    token = _watcher.set(tell)
    try:
        yield
    finally:
        _watcher.reset(token)


def told(done: int, amount: int) -> None:
    """Tell whoever watches this work how much of it is ready."""
    if (tell := _watcher.get()) is not None:
        tell(done, amount)


def _gathered(found: Iterable[list[Result]], amount: int) -> list[Result]:
    results: list[Result] = []
    for part in found:
        results += part
        told(len(results), amount)
    return results


def _in_parts(texts: Sequence[Texts]) -> list[Sequence[Texts]]:
    return [texts[start:start + _PART] for start in range(0, len(texts), _PART)]


def _in_processes(work: Callable[[str, str], Result], texts: Sequence[Texts], processes: int) -> list[Result]:
    parts = _in_parts(texts)
    # A fork of a process with a window or with threads may stop for good.
    with ProcessPoolExecutor(processes, multiprocessing.get_context("spawn"), _leave_the_stop_to_the_first) as pool:
        try:
            return _gathered(pool.map(_of_part, [work] * len(parts), parts), len(texts))
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise


def for_each(work: Callable[[str, str], Result], texts: Sequence[Texts]) -> list[Result]:
    """What ``work``, a function of a module, says of every pair of texts, in their order."""
    processes = min(_MOST_PROCESSES, os.cpu_count() or 1)
    main = sys.modules.get("__main__")
    # Another process begins with the file of this one, which a program given on the standard input does not have.
    # The launcher of Windows has no such file either, but it is found by its name.
    typed = getattr(main, "__spec__", None) is None and not os.path.exists(getattr(main, "__file__", None) or os.devnull)
    if len(texts) >= LEAST and processes >= 2 and not typed:
        try:
            return _in_processes(work, texts, processes)
        except (OSError, ImportError, BrokenProcessPool, RuntimeError):
            # A system without room for more processes, or one that forbids them.
            pass
    return _gathered((_of_part(work, part) for part in _in_parts(texts)), len(texts))
