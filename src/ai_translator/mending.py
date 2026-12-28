"""--mend: the sure slips of a finished translation are translated again by themselves, each with its remark."""

from collections.abc import Callable
from typing import NamedTuple

from .fixes import Fixes
from .pipeline import Glossary, Progress, RejectedAnswer, Requests
from .proofreading import Proofreading
from .provider import ProviderError, ProviderRefusal

# More slips than that come from one cause, such as a wrong name in the glossary, which is mended there.
MENDED_AT_ONCE = 50
# The doubts that --mend-of can take too: what one paragraph alone tells against its translation.
MENDABLE = ("meaning_changed", "number_changed", "speech_lost", "unverified")


class Mended(NamedTuple):
    found: int
    mended: int
    # Why the run went no further, such as a spent limit. The book is complete without it.
    stopped: ProviderError | None


def mend(requests: Requests, fixes: Fixes, proofreading: Proofreading, stage: str, glossary: Glossary, notes: dict[str, str],
         own_terms: Glossary, progress: Progress, mended: Callable[[str, str], None]) -> Mended:
    """Ask once for every paragraph with a sure slip and keep the answer only if the slip is gone.

    The new text is stored as a fix, so later runs of the book have it. ``mended`` receives both texts.
    """
    wanted = [(piece, remark) for piece, remark in proofreading.mendable() if not fixes.settled(piece.unit, remark)]
    kept = 0
    for number, (piece, remark) in enumerate(wanted[:MENDED_AT_ONCE], 1):
        progress("Исправление", number, min(len(wanted), MENDED_AT_ONCE))
        before = fixes.text(piece.unit)
        unchecked: list[tuple[int, str]] = []
        try:
            text = fixes.ask(requests, stage, piece.unit, remark, glossary, notes, own_terms, renew=False, unchecked=unchecked)
        except (RejectedAnswer, ProviderRefusal):
            text = None
        except ProviderError as exc:
            return Mended(len(wanted), kept, exc)
        if text is None or proofreading.still_wrong(piece, text, glossary):
            fixes.remember(requests.db, piece.unit, remark)
            continue
        fixes.save(requests.db, piece.unit, text)
        fixes.remember(requests.db, piece.unit, remark)
        proofreading.replaced(piece, text, [note for _, note in unchecked])
        kept += 1
        mended(before, fixes.text(piece.unit))
    return Mended(len(wanted), kept, None)
