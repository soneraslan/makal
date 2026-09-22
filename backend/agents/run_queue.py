"""İptal edilebilir, süreç içi makale üretim kuyruğu.

Kuyruk metin çıktısını diske yazmaz. Kalıcı ``runs.json`` yalnızca durum ve
metadata taşır; bu sayede yeniden başlatma sonrası yarım bir taslak yanlışlıkla
tamamlanmış görünmez.
"""
import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable, Dict, Optional

from backend.projects.run_store import run_store
from config import settings


Executor = Callable[[], Awaitable[Dict[str, Any]]]


@dataclass
class QueuedPaperRun:
    project_id: str
    run_id: str
    execute: Executor
    task: Optional[asyncio.Task] = None
    result: Optional[Dict[str, Any]] = None
    cancel_requested: bool = False


class PaperRunQueue:
    """Ağır makale üretimlerini sınırlı sayıda çalışanla yürütür."""

    def __init__(
        self,
        max_workers: Optional[int] = None,
        max_retries: Optional[int] = None,
        retry_delay_seconds: Optional[float] = None,
    ):
        self.max_workers = max(1, max_workers or settings.MAX_PARALLEL_PAPER_RUNS)
        self.max_retries = max(0, settings.PAPER_RUN_MAX_RETRIES
                               if max_retries is None else max_retries)
        self.retry_delay_seconds = max(0.0, settings.PAPER_RUN_RETRY_DELAY_SECONDS
                                       if retry_delay_seconds is None else retry_delay_seconds)
        self._queue: asyncio.Queue[QueuedPaperRun] = asyncio.Queue()
        self._jobs: Dict[str, QueuedPaperRun] = {}
        self._workers = []
        self._started = False
        self._stopping = False

    async def start(self) -> None:
        if self._started:
            return
        self._stopping = False
        self._started = True
        self._workers = [
            asyncio.create_task(self._worker(), name=f"paper-run-worker-{number}")
            for number in range(self.max_workers)
        ]

    async def stop(self) -> None:
        """Sunucu kapanırken çalışan işleri iptal edilir; durumları korunur."""
        if not self._started:
            return
        self._stopping = True
        for job in self._jobs.values():
            if job.task and not job.task.done():
                job.cancel_requested = True
                job.task.cancel()
        for worker in self._workers:
            worker.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers = []
        self._started = False

    async def submit(self, project_id: str, run_id: str, execute: Executor) -> None:
        await self.start()
        job = QueuedPaperRun(project_id=project_id, run_id=run_id, execute=execute)
        self._jobs[run_id] = job
        await self._queue.put(job)

    def result(self, run_id: str) -> Optional[Dict[str, Any]]:
        job = self._jobs.get(run_id)
        return job.result if job else None

    async def cancel(self, project_id: str, run_id: str) -> Optional[Dict[str, Any]]:
        job = self._jobs.get(run_id)
        run = run_store.get(project_id, run_id)
        if not run:
            return None
        if run.get("status") not in {"queued", "running", "cancelling"}:
            return run

        if not job:
            # Bu ancak kuyruk belleği kaybedilmişse olur. Eski sürecin işi
            # zaten devam edemez; kalıcı kaydı güvenle iptal edilmiş sayarız.
            return run_store.update(
                project_id, run_id, status="cancelled", finished_at=self._now(),
                error="Çalıştırma bellekte bulunamadığı için iptal edildi.",
            )

        job.cancel_requested = True
        if job.task and not job.task.done():
            run_store.update(project_id, run_id, status="cancelling")
            job.task.cancel()
        else:
            run_store.update(project_id, run_id, status="cancelling")
        return run_store.get(project_id, run_id)

    async def _worker(self) -> None:
        while True:
            job = await self._queue.get()
            try:
                if job.cancel_requested:
                    run_store.update(job.project_id, job.run_id, status="cancelled",
                                     finished_at=self._now())
                    continue

                attempt = 0
                while True:
                    attempt += 1
                    run_store.update(
                        job.project_id, job.run_id, status="running", attempt=attempt,
                        max_attempts=self.max_retries + 1,
                    )
                    job.task = asyncio.create_task(job.execute())
                    job.result = await job.task
                    retryable = bool(job.result.get("retryable_sections"))
                    if not retryable or attempt > self.max_retries:
                        break
                    run_store.update(
                        job.project_id, job.run_id, status="retrying", attempt=attempt,
                        retry_sections=list(job.result["retryable_sections"]),
                    )
                    await asyncio.sleep(self.retry_delay_seconds)

                status = job.result.get("status", "completed")
                run_store.update(job.project_id, job.run_id, status=status,
                                 completed_sections=list(job.result.get("sections", {}).keys()),
                                 attempts=attempt, finished_at=self._now())
            except asyncio.CancelledError:
                if job.cancel_requested:
                    run_store.update(job.project_id, job.run_id, status="cancelled",
                                     finished_at=self._now())
                if self._stopping or not job.cancel_requested:
                    raise
            except Exception as exc:
                run_store.update(job.project_id, job.run_id, status="failed",
                                 error=str(exc), finished_at=self._now())
            finally:
                self._queue.task_done()

    @staticmethod
    def _now() -> str:
        return datetime.now().isoformat(timespec="seconds")


paper_run_queue = PaperRunQueue()
