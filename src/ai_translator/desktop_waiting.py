"""Long work of the window beside its event loop: the window stays alive, shows how much is ready and lets the person stop it."""

import gc
from collections.abc import Callable
from typing import TypeVar

from PySide6.QtCore import QEventLoop, Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import QApplication, QProgressDialog

from .together import Stopped, watched

Result = TypeVar("Result")

# Shorter work ends before anybody could read what goes on.
_SHOWN_AFTER = 700
_LEAST_WIDTH = 380
_TIDIED_EVERY = 3000


class _Worker(QThread):
    ready = Signal(int, int)

    def __init__(self, work: Callable[[], object]):
        super().__init__()
        self._work = work
        self.stopped = False
        self.result: object = None
        self.error: BaseException | None = None

    def _tell(self, done: int, amount: int) -> None:
        if self.stopped:
            raise Stopped
        self.ready.emit(done, amount)

    def run(self) -> None:
        try:
            with watched(self._tell):
                self.result = self._work()
        except BaseException as exc:  # The window raises it where the work was asked for.
            self.error = exc


def awaited(parent, title: str, work: Callable[[], Result]) -> Result:
    """The result of ``work``, or what it raises; ``Stopped`` when the person would not wait."""
    worker, loop = _Worker(work), QEventLoop()
    dialog = QProgressDialog(title, "Остановить", 0, 0, parent)
    dialog.setWindowTitle("Подождите")
    dialog.setMinimumWidth(_LEAST_WIDTH)
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.setAutoClose(False)
    dialog.setAutoReset(False)
    # The dialog would show itself by its own guess of the time.
    dialog.setMinimumDuration(2 ** 31 - 1)

    def show(done: int, amount: int) -> None:
        # A second pass over the book begins from the start again.
        dialog.setMaximum(amount)
        dialog.setValue(done)

    def stop() -> None:
        worker.stopped = True
        dialog.setLabelText("Останавливается…")
        dialog.setCancelButton(None)
        # A press hides the dialog, and nothing else may begin before this work has ended.
        QTimer.singleShot(0, dialog, dialog.show)

    worker.ready.connect(show)
    worker.finished.connect(loop.quit)
    dialog.canceled.connect(stop)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(dialog.show)
    timer.start(_SHOWN_AFTER)
    # Python throws away unreachable objects in whatever thread happens to make new ones. Closed windows are among them,
    # and Qt crashes when a widget is destroyed outside the thread of the window, so only this thread tidies meanwhile.
    collected = gc.isenabled()
    gc.disable()
    tidying = QTimer()
    tidying.timeout.connect(lambda: gc.collect(1))
    if collected:
        tidying.start(_TIDIED_EVERY)
    QApplication.setOverrideCursor(Qt.CursorShape.BusyCursor)
    worker.start()
    try:
        loop.exec()
        worker.wait()
    finally:
        QApplication.restoreOverrideCursor()
        timer.stop()
        tidying.stop()
        if collected:
            gc.enable()
        dialog.hide()
        dialog.deleteLater()
    if worker.stopped:
        raise Stopped
    if worker.error is not None:
        raise worker.error
    return worker.result  # type: ignore[return-value]
