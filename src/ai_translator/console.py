import sys
from collections.abc import Iterator
from contextlib import contextmanager
from io import TextIOWrapper

from .together import LEAST, watched


def configure_output() -> None:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")


@contextmanager
def counted(title: str, quiet: bool = False) -> Iterator[None]:
    """One line of a terminal that says how much of the long work inside is ready; a file or another program gets none of it."""
    if quiet or not sys.stderr.isatty():
        yield
        return
    shown = 0

    def tell(done: int, amount: int) -> None:
        nonlocal shown
        # A short book is ready before anybody could read the line.
        if amount < LEAST:
            return
        line = f"{title}: {done * 100 // amount} %"
        print(f"\r{line}{' ' * (shown - len(line))}", end="", file=sys.stderr, flush=True)
        shown = len(line)

    try:
        with watched(tell):
            yield
    finally:
        if shown:
            print(f"\r{' ' * shown}\r", end="", file=sys.stderr, flush=True)
