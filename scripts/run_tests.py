"""The tests of ``python -m unittest discover -s tests`` in several processes, which takes about half of the time."""

import argparse
import os
import re
import subprocess
import sys
import time
import unittest
from collections.abc import Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

TESTS = Path(__file__).resolve().parent.parent / "tests"
_WINDOW = re.compile(r"PySide6|ai_translator\.desktop|ai_translator import desktop|test_desktop")


def _tests(suite: Iterable) -> Iterator[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestCase):
            yield item
        else:
            yield from _tests(item)


def batches(names: Sequence[str], jobs: int) -> list[list[str]]:
    """The tests of the window apart from the others: a process of theirs starts long, on macOS for most of a minute."""
    windows = {path.stem for path in TESTS.glob("test_*.py") if _WINDOW.search(path.read_text(encoding="utf-8"))}
    window = [name for name in names if name.partition(".")[0] in windows]
    other = [name for name in names if name.partition(".")[0] not in windows]
    shares = 1 if sys.platform == "darwin" else max(1, jobs // 2)
    # Tests of one module stand together, and every batch takes some from each of the longest modules.
    return [batch for tests, amount in ((window, shares), (other, jobs * 2)) for start in range(amount) if (batch := tests[start::amount])]


def run(names: list[str]) -> tuple[int, int, str, float]:
    started = time.monotonic()
    # The names go through a file: Windows takes no longer command than 32 thousand characters.
    done = subprocess.run([sys.executable, "-c", "import sys, unittest; unittest.main(module=None, argv=['tests', *sys.stdin.read().split()])"],
                          input="\n".join(names).encode(), cwd=TESTS, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = done.stdout.decode("utf-8", "replace")
    found = re.search(r"^Ran (\d+) tests? in", output, re.MULTILINE)
    return done.returncode, int(found[1]) if found else 0, output, time.monotonic() - started


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1, help="processes at a time")
    parser.add_argument("-p", "--pattern", default="test*.py", help="names of the files, as unittest takes them")
    options = parser.parse_args(arguments)
    jobs = max(1, options.jobs)
    started = time.monotonic()
    loader = unittest.TestLoader()
    names = [test.id() for test in _tests(loader.discover(str(TESTS), options.pattern))]
    if loader.errors or not names:
        print("\n".join(loader.errors) or "no tests")
        return 1
    ran = failed = 0
    with ThreadPoolExecutor(jobs) as pool:
        waiting = {pool.submit(run, batch): batch for batch in batches(names, jobs)}
        for number, future in enumerate(as_completed(waiting), 1):
            code, amount, output, seconds = future.result()
            wanted = len(waiting[future])
            ran += amount
            print(f"batch {number} of {len(waiting)}: {amount} of {wanted} tests in {seconds:.0f} s", flush=True)
            if code != 0 or amount != wanted:
                failed += 1
                print(f"{'=' * 70}\n{output}\nexit code {code}\n{'=' * 70}", flush=True)
    print(f"{ran} of {len(names)} tests in {time.monotonic() - started:.0f} s: {f'{failed} batches failed' if failed else 'all pass'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
