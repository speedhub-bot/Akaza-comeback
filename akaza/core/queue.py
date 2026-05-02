"""Job queue with per-tier concurrency caps + cancel-from-anywhere.

Tiers
-----
* Admin   — unlimited concurrent active jobs, queue-priority over everyone.
* VIP     — up to ``VIP_MAX_ACTIVE_JOBS`` (default 2), queue-priority over free.
* Free    — up to ``FREE_MAX_ACTIVE_JOBS`` (default 1).

Overall cap across the whole bot is ``MAX_CONCURRENT_JOBS`` (default 4).

Each scheduled job carries a ``job_id`` (random hex), a per-job
``asyncio.Event`` used by callers to wait for completion, and a
``cancel_flag`` (boolean ``threading.Event``-like wrapper) any worker
can poll to abort early.

This module is import-safe — it does not start the consumer loop until
``start()`` is called from ``bot.main``.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from .. import config

logger = logging.getLogger(__name__)


@dataclass(order=True)
class _PriEntry:
    """Heap-friendly wrapper.  Lower priority value = served first."""
    priority: int
    seq: int = field(compare=True)
    job: "Job" = field(compare=False)


class CancelFlag:
    """Tiny bool wrapper that survives across threads/coroutines."""

    __slots__ = ("_v",)

    def __init__(self) -> None:
        self._v: bool = False

    def set(self) -> None:
        self._v = True

    def is_set(self) -> bool:
        return self._v

    def __bool__(self) -> bool:  # convenience
        return self._v


@dataclass
class Job:
    job_id: str
    user_id: int
    is_admin: bool
    is_premium: bool
    coro_factory: Callable[["Job"], Awaitable[Any]]
    label: str = "session"
    cancel_flag: CancelFlag = field(default_factory=CancelFlag)
    submitted_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    status: str = "queued"   # queued | running | done | cancelled | failed
    result: Any = None
    error: str | None = None
    done_event: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def per_user_cap(self) -> int | None:
        return config.per_user_active_cap(self.is_admin, self.is_premium)


class JobQueue:
    """Single-process priority queue with per-user gating.

    Submit with :meth:`submit`, await :pyattr:`Job.done_event` to know
    when a particular job is finished.  Cancel with :meth:`cancel`
    (sets the job's ``cancel_flag``; workers must poll it).
    """

    def __init__(self) -> None:
        self._waiters: List[_PriEntry] = []
        self._seq: int = 0
        self._jobs: Dict[str, Job] = {}
        self._user_active: Dict[int, int] = {}
        self._active_total: int = 0
        # Wake the consumer when a slot frees up *or* a job submits.
        self._wake: Optional[asyncio.Event] = None
        self._consumer_task: Optional[asyncio.Task[None]] = None

    # ── lifecycle ───────────────────────────────────────────────────────
    def start(self) -> None:
        """Boot the consumer loop.  Must be called from inside the running
        asyncio event loop (e.g. ``bot.main``)."""
        if self._consumer_task and not self._consumer_task.done():
            return
        self._wake = asyncio.Event()
        self._consumer_task = asyncio.create_task(self._consume(), name="akaza-queue")

    async def stop(self) -> None:
        if self._consumer_task:
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except (asyncio.CancelledError, Exception):
                pass

    # ── submit / cancel ─────────────────────────────────────────────────
    def submit(
        self,
        *,
        user_id: int,
        is_admin: bool,
        is_premium: bool,
        coro_factory: Callable[[Job], Awaitable[Any]],
        label: str = "session",
    ) -> Job:
        priority = 0 if is_admin else (1 if is_premium else 2)
        self._seq += 1
        job = Job(
            job_id=secrets.token_hex(4),
            user_id=user_id,
            is_admin=is_admin,
            is_premium=is_premium,
            coro_factory=coro_factory,
            label=label,
        )
        self._jobs[job.job_id] = job

        import heapq

        heapq.heappush(self._waiters, _PriEntry(priority, self._seq, job))
        if self._wake:
            self._wake.set()
        return job

    def cancel(self, job_id: str, requester_id: int) -> bool:
        """Cancel a queued or running job.  Returns ``True`` if the job
        existed and the caller was permitted to cancel it.
        """
        job = self._jobs.get(job_id)
        if not job:
            return False
        if requester_id != job.user_id and requester_id != config.ADMIN_ID:
            return False
        if job.status in ("done", "cancelled", "failed"):
            return True
        job.cancel_flag.set()
        if job.status == "queued":
            # Pop from waiters lazily — flag is enough.
            job.status = "cancelled"
            job.finished_at = time.time()
            job.done_event.set()
        return True

    # ── introspection ───────────────────────────────────────────────────
    def position(self, user_id: int) -> int:
        """1-based position of the user's earliest queued job in the
        wait list (0 if no queued job)."""
        # Iterate in heap order — not perfect for ties but good enough.
        sorted_waiters = sorted(self._waiters)
        n = 0
        for entry in sorted_waiters:
            if entry.job.status != "queued":
                continue
            n += 1
            if entry.job.user_id == user_id:
                return n
        return 0

    def active_total(self) -> int:
        return self._active_total

    def queued_total(self) -> int:
        return sum(1 for e in self._waiters if e.job.status == "queued")

    def active_jobs(self) -> list[Job]:
        return [j for j in self._jobs.values() if j.status == "running"]

    def get(self, job_id: str) -> Optional[Job]:
        return self._jobs.get(job_id)

    # ── consumer loop ───────────────────────────────────────────────────
    async def _consume(self) -> None:
        import heapq
        assert self._wake is not None
        try:
            while True:
                # Wait for work.
                if not self._waiters or self._active_total >= config.MAX_CONCURRENT_JOBS:
                    self._wake.clear()
                    await self._wake.wait()

                # Try to dispatch as many ready jobs as possible.
                deferred: List[_PriEntry] = []
                while self._waiters and self._active_total < config.MAX_CONCURRENT_JOBS:
                    entry = heapq.heappop(self._waiters)
                    job = entry.job
                    if job.status != "queued":
                        # Cancelled while queued — drop it.
                        continue
                    cap = job.per_user_cap
                    if cap is not None and self._user_active.get(job.user_id, 0) >= cap:
                        # User already at their per-tier cap — defer.
                        deferred.append(entry)
                        continue
                    asyncio.create_task(self._run(job), name=f"job-{job.job_id}")
                # Re-queue everything we couldn't dispatch.
                for e in deferred:
                    heapq.heappush(self._waiters, e)
        except asyncio.CancelledError:
            return
        except Exception:
            logger.exception("queue consumer crashed")
            raise

    async def _run(self, job: Job) -> None:
        job.status = "running"
        job.started_at = time.time()
        self._active_total += 1
        self._user_active[job.user_id] = self._user_active.get(job.user_id, 0) + 1
        try:
            job.result = await job.coro_factory(job)
            job.status = "done" if job.status == "running" else job.status
        except asyncio.CancelledError:
            job.status = "cancelled"
        except Exception as exc:
            logger.exception("job %s failed", job.job_id)
            job.status = "failed"
            job.error = str(exc)
        finally:
            job.finished_at = time.time()
            job.done_event.set()
            self._active_total -= 1
            self._user_active[job.user_id] = max(
                0, self._user_active.get(job.user_id, 0) - 1
            )
            # Wake the consumer so the next queued user can be admitted.
            if self._wake:
                self._wake.set()


# Singleton instance — handlers import this directly.
queue = JobQueue()
