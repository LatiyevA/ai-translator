"""Work on the paragraphs of a long book on several processors at once."""

import multiprocessing
import os
import signal
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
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


def _in_processes(work: Callable[[str, str], Result], texts: Sequence[Texts], processes: int) -> list[Result]:
    parts = [texts[start:start + _PART] for start in range(0, len(texts), _PART)]
    # A fork of a process with a window or with threads may stop for good.
    with ProcessPoolExecutor(processes, multiprocessing.get_context("spawn"), _leave_the_stop_to_the_first) as pool:
        try:
            return [result for found in pool.map(_of_part, [work] * len(parts), parts) for result in found]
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
    if len(texts) < LEAST or processes < 2 or typed:
        return _of_part(work, texts)
    try:
        return _in_processes(work, texts, processes)
    except (OSError, ImportError, BrokenProcessPool, RuntimeError):
        # A system without room for more processes, or one that forbids them.
        return _of_part(work, texts)
