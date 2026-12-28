"""The tests of ``python -m unittest discover -s tests`` in several processes, which takes a fraction of the time."""

import argparse
import os
import re
import subprocess
import sys
import time
import unittest
from collections.abc import Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TESTS = Path(__file__).resolve().parent.parent / "tests"
# A process starts for a second or so, and the longest one decides when all is over.
BATCHES_FOR_A_JOB, LEAST_BATCHES, SLOWEST_SHOWN = 4, 16, 5


def _tests(suite: Iterable) -> Iterator[unittest.TestCase]:
    for item in suite:
        if isinstance(item, unittest.TestCase):
            yield item
        else:
            yield from _tests(item)


def run(names: list[str]) -> tuple[int, str, float]:
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-m", "unittest", *names], cwd=TESTS, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    return done.returncode, done.stdout.decode("utf-8", "replace"), time.monotonic() - started


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-j", "--jobs", type=int, default=os.cpu_count() or 1, help="processes at a time")
    jobs = max(1, parser.parse_args(arguments).jobs)
    started = time.monotonic()
    loader = unittest.TestLoader()
    names = [test.id() for test in _tests(loader.discover(str(TESTS)))]
    if loader.errors:
        print("\n".join(loader.errors))
        return 1
    # Tests of one module stand together, and every batch takes some from each of the longest modules.
    step = max(LEAST_BATCHES, jobs * BATCHES_FOR_A_JOB)
    batches = [batch for start in range(step) if (batch := names[start::step])]
    ran = failed = 0
    times = []
    with ThreadPoolExecutor(jobs) as pool:
        for number, (code, output, seconds) in enumerate(pool.map(run, batches), 1):
            amount = int(found[1]) if (found := re.search(r"^Ran (\d+) tests? in", output, re.MULTILINE)) else 0
            ran += amount
            times.append(seconds)
            if code != 0 or amount != len(batches[number - 1]):
                failed += 1
                print(f"{'=' * 70}\nbatch {number}: exit code {code}, {amount} of {len(batches[number - 1])} tests\n{output}", flush=True)
    print(f"{ran} of {len(names)} tests in {time.monotonic() - started:.0f} s, {len(batches)} batches in {jobs} processes, "
          f"the longest {', '.join(f'{seconds:.0f}' for seconds in sorted(times, reverse=True)[:SLOWEST_SHOWN])} s: "
          f"{f'{failed} failed' if failed else 'all pass'}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
