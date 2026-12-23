"""How long a stage of the run has left, judged by its latest steps."""

# Seconds per batch below which a progress step came from the cache rather than from a request.
FAST_STEP = 0.25
# Steps that set the pace of the time-left estimate.
WINDOW = 8


class Pace:
    """Parallel chapters interleave stages («Перевод 4/9», «Редактура 2/9»), so each stage keeps its own pace."""

    def __init__(self) -> None:
        # The step a stage reached last, the moment, and the latest steps that did work.
        self.stages: dict[tuple[str | None, int], tuple[int, float, list[tuple[float, int]]]] = {}
        self.waiting_until = float("-inf")

    def step(self, stage: str | None, current: int, total: int, now: float) -> None:
        """The stage begins the step ``current``."""
        entry = self.stages.get((stage, total))
        if entry is None or current <= entry[0]:
            entry = (current, now, [])
        previous, previous_at, samples = entry
        # A wait may end sooner than announced.
        now = max(now, previous_at)
        if current > previous:
            if samples:
                # Parallel lanes report steps at the same moment; those steps did work too, so they stay in.
                samples = [*samples, (now, current)][-WINDOW:]
            elif (now - previous_at) / (current - previous) >= FAST_STEP:
                # Batches read from the cache arrive at once after a resume; the pace starts with a step that
                # did work, and later only the latest steps count, so the estimate follows the current speed.
                samples = [(previous_at, previous), (now, current)]
        self.stages[stage, total] = (current, now, samples)

    def wait(self, seconds: float, now: float) -> None:
        """The run asks nothing for so long, such as until a limit is reset. The wait is no part of the speed."""
        # Parallel chapters meet the same limit, and each says so.
        added = now + seconds - max(now, self.waiting_until)
        if added <= 0:
            return
        self.waiting_until = now + seconds
        # Work before the wait moves next to the work after it, and until then the rest of the wait is time left.
        self.stages = {key: (current, at + added, [(moment + added, step) for moment, step in samples])
                       for key, (current, at, samples) in self.stages.items()}

    def remaining(self, stage: str | None, total: int, now: float) -> float | None:
        """Seconds to the end of the stage, or None while its speed is unknown. The time counts down between steps."""
        current, step_at, samples = self.stages.get((stage, total), (0, now, []))
        if len(samples) < 2 or samples[-1][1] <= samples[0][1]:
            return None
        pace = (samples[-1][0] - samples[0][0]) / (samples[-1][1] - samples[0][1])
        return max(0.0, pace * (total - current + 1) - (now - step_at))


def rough_time(seconds: float) -> str:
    """«≈ 40 мин» and «≈ 3 ч»: the pace of a model changes too much for anything finer."""
    minutes = max(1, round(seconds / 60))
    if minutes < 90:
        return f"≈ {minutes} мин"
    hours = seconds / 3600
    return f"≈ {round(hours * 2) / 2:g} ч".replace(".", ",") if hours < 10 else f"≈ {hours:.0f} ч"
