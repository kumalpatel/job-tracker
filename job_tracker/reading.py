"""Reading the job systems side by side.

Each job system has a line: one thread, with a fetcher of its own, that does one thing at a time. So each
system still gets one request at a time, spaced as its own limits say, while the others go on. The lines only
ask sites and read their answers. Whatever they find goes to the main program through `results()`, and only
that writes to the database.

Nothing here waits for a site longer than the run has:

- Reading ends at limits.READ_FOR_S. No request starts after that, and what's still in line comes back LEFT.
- A request under way then has limits.FINISH_S to finish. A line that still says nothing is left behind (its
  thread is a daemon), and what it was reading comes back NO_ANSWER.
- One company gets at most limits.ONE_COMPANY_S.

With one shared fetcher instead of one for each system there's a single line, which reads everything one at a
time, in the order it was given. The results are the same (tests/test_side_by_side.py compares them).
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Any, Literal

from . import limits
from .care import WorkdayCare
from .fetch import Fetcher

log = logging.getLogger(__name__)


class Clock:
    """Real time. Tests use a faster one."""

    def now(self) -> float:
        return time.monotonic()

    def wait(self, seconds: float, wake: threading.Event) -> None:
        wake.wait(seconds)

    def get(self, results: queue.SimpleQueue, seconds: float) -> Any:
        """The next result, or queue.Empty after that long."""
        return results.get(timeout=max(seconds, 0.0))


CLOCK = Clock()

How = Literal["done", "left", "not_today", "no_answer"]
"""done: it was tried (its value says how that went). left: there was no time. not_today: Workday care.
no_answer: it was under way when time ran out, and never came back."""


@dataclass(eq=False)
class Task:
    system: str
    run: Callable[[Any, LineStop], Any]
    """Given the line's fetcher and when to stop. Handles its own errors."""
    about: Any = None
    """What it's for; the caller's own."""
    server: str | None = None
    """A Workday company's server group. Others have none."""
    company_id: int = 0
    longest: float | None = field(default_factory=lambda: limits.ONE_COMPANY_S)
    """Indeed's searches have only the run's own limit (None)."""


class LineStop:
    """When a line has to stop asking: fetch.Stop."""

    def __init__(self, clock: Clock, until: float, wake: threading.Event):
        self._clock, self._until, self._wake = clock, until, wake
        self._company_until: float | None = None

    def start(self, longest: float | None) -> None:
        """A new task, which may take this long. None: as long as the run has."""
        self._company_until = None if longest is None else self._clock.now() + longest

    def run_over(self, late: float = 0.0) -> bool:
        return self._wake.is_set() or self._clock.now() >= self._until + late

    def over(self, late: float = 0.0) -> bool:
        return self.run_over(late) or (self._company_until is not None and self._clock.now() >= self._company_until + late)

    def wait(self, seconds: float) -> None:
        now = self._clock.now()
        ends = min(self._until, self._company_until if self._company_until is not None else self._until)
        if (seconds := min(seconds, ends - now)) > 0:
            self._clock.wait(seconds, self._wake)


@dataclass(eq=False)
class _Crashed:
    error: BaseException


class _Line(threading.Thread):
    def __init__(self, name: str, fetcher: Fetcher, *, owned: bool, out: queue.SimpleQueue, clock: Clock, until: float, wake: threading.Event, care: WorkdayCare):
        super().__init__(name=f"line-{name}", daemon=True)
        self._fetcher, self._owned, self._out, self._clock, self._until, self._care = fetcher, owned, out, clock, until, care
        self._stop_at = LineStop(clock, until, wake)
        self._inbox: queue.SimpleQueue[Task | None] = queue.SimpleQueue()
        self._todo: list[Task] = []
        self._closed = False
        self._workday_from = 0.0
        self.doing: Task | None = None

    def add(self, task: Task) -> None:
        self._inbox.put(task)

    def close(self) -> None:
        self._inbox.put(None)

    def run(self) -> None:
        if hasattr(self._fetcher, "stop"):
            self._fetcher.stop = self._stop_at  # type: ignore[attr-defined]
        try:
            while self._take_in():
                if self._stop_at.run_over():
                    self._give_back(self._todo, "left")
                elif (task := self._next()) is not None:
                    self._do(task)
        except BaseException as exc:  # a bug in here must end the run, not leave it waiting
            self._out.put((None, "crashed", _Crashed(exc)))
        finally:
            if self._owned and hasattr(self._fetcher, "close"):
                self._fetcher.close()  # type: ignore[attr-defined]

    def _take_in(self) -> bool:
        """What was added meanwhile. Waits for some when there's nothing to do; False once it's closed."""
        while not self._closed:
            try:
                task = self._inbox.get(block=not self._todo)
            except queue.Empty:
                break
            if task is None:
                self._closed = True
            else:
                self._todo.append(task)
        return not self._closed

    def _give_back(self, tasks: list[Task], how: How) -> None:
        for task in list(tasks):
            self._todo.remove(task)
            self._out.put((task, how, None))

    def _ready_at(self, task: Task) -> float | None:
        if task.server is None:
            return 0.0
        free = self._care.free_at(task.server)
        return None if free is None else max(free, self._workday_from)

    def _next(self) -> Task | None:
        """The first in line that may be asked now. None: nothing can be yet (it waited a little)."""
        ready = [(task, self._ready_at(task)) for task in self._todo]
        self._give_back([t for t, at in ready if at is None or at >= self._until], "not_today")
        waiting = [(t, at) for t, at in ready if at is not None and at < self._until]
        if not waiting:
            return None
        now = self._clock.now()
        for task, at in waiting:
            if at <= now:
                self._todo.remove(task)
                return task
        self._stop_at.wait(min(5.0, min(at for _, at in waiting) - now))  # not long: something may be added
        return None

    def _do(self, task: Task) -> None:
        self.doing = task
        self._stop_at.start(task.longest)
        try:
            value = task.run(self._fetcher, self._stop_at)
        except BaseException as exc:
            self._out.put((task, "crashed", _Crashed(exc)))
        else:
            if task.server is not None:
                self._workday_from = self._clock.now() + limits.WORKDAY_PAUSE_S
                self._care.asked(task.company_id, task.server, blocked=value.blocked, retry_after=value.retry_after)
            self._out.put((task, "done", value))
        finally:
            self._stop_at.start(None)
            self.doing = None


_left_behind: list[threading.Thread] = []


def left_behind() -> set[str]:
    """The job systems a line of this process may still have a request open at."""
    return {t.name.removeprefix("line-") for t in _left_behind if t.is_alive()}


def still_going() -> bool:
    """A line from this process is still waiting for a site. Python would wait for it (or for threads it
    started) before exiting, so run_feed.py ends the process itself then."""
    return bool(left_behind())


@dataclass
class Reading:
    """Give it one `fetcher` to read one at a time, or `fetcher_for` (a new one for each system) to read side
    by side. Use it as a context manager: leaving it stops every line."""

    fetcher: Fetcher | None = None
    fetcher_for: Callable[[str], Fetcher] | None = None
    care: WorkdayCare | None = None
    clock: Clock = field(default_factory=lambda: CLOCK)

    def __post_init__(self) -> None:
        self._until = self.clock.now() + limits.READ_FOR_S
        self._out: queue.SimpleQueue = queue.SimpleQueue()
        self._wake = threading.Event()
        self._lines: dict[str, _Line] = {}
        self._waiting: dict[Task, None] = {}

    def __enter__(self) -> Reading:
        return self

    def __exit__(self, *exc: object) -> None:
        self._wake.set()
        for line in self._lines.values():
            line.close()
        for line in self._lines.values():
            if line.doing is None:
                line.join(timeout=2)
            if line.is_alive():
                _left_behind.append(line)

    def add(self, task: Task) -> None:
        name = task.system if self.fetcher_for else "all"
        if (line := self._lines.get(name)) is None:
            fetcher = self.fetcher_for(task.system) if self.fetcher_for else self.fetcher
            line = self._lines[name] = _Line(
                name, fetcher, owned=self.fetcher_for is not None, out=self._out, clock=self.clock, until=self._until, wake=self._wake, care=self.care or WorkdayCare(self.clock.now)
            )  # type: ignore[arg-type]
            line.start()
        self._waiting[task] = None
        line.add(task)

    def results(self) -> Iterator[tuple[Task, How, Any]]:
        """Each task as it ends, until none is left. More can be added on the way."""
        while self._waiting:
            try:
                task, how, value = self.clock.get(self._out, self._until + limits.FINISH_S - self.clock.now())
            except queue.Empty:
                break
            if isinstance(value, _Crashed):
                raise value.error
            del self._waiting[task]
            yield task, how, value
        doing = {line.doing for line in self._lines.values()}
        self._wake.set()
        for task in list(self._waiting):
            del self._waiting[task]
            if task in doing:
                log.warning("%s didn't answer in time, so the run goes on without it", task.system)
            yield task, "no_answer" if task in doing else "left", None
