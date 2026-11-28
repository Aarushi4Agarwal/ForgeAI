"""Background execution of long-running factory work.

LLM stages take tens of seconds on a CPU, far too long to hold an HTTP
request open. Requests therefore validate input, mark the run's
``active_job`` and hand the work to a ``JobRunner``; the UI polls real
status and events.

``ThreadJobRunner`` uses a small thread pool (Ollama serialises generation
anyway, so more workers would not make runs faster). ``InlineJobRunner``
runs jobs synchronously and is used by tests for determinism.
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from app.core.logging import get_logger

logger = get_logger(__name__)

Job = Callable[[], None]


class JobRunner(Protocol):
    def submit(self, run_id: str, job_name: str, job: Job) -> None: ...


class ThreadJobRunner:
    def __init__(self, max_workers: int = 2) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="forge-job")

    def submit(self, run_id: str, job_name: str, job: Job) -> None:
        logger.info("Job submitted", extra={"context": {"run_id": run_id, "job": job_name}})
        self._executor.submit(job)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


class InlineJobRunner:
    def submit(self, run_id: str, job_name: str, job: Job) -> None:
        job()
