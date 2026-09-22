"""Kalıcı makale kuyruğunun iptal ve yeniden başlatma davranışı."""
import asyncio
import shutil
import tempfile
import unittest

from backend.agents.run_queue import PaperRunQueue
from backend.projects.project_store import project_store
from backend.projects.run_store import run_store


class PaperRunQueueTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="makal_runs_")
        self.original_root = project_store.root
        project_store.root = self.tmp
        project_store.create_project(title="Kuyruk Testi", project_id="queue-test")

    def tearDown(self):
        project_store.root = self.original_root
        shutil.rmtree(self.tmp, ignore_errors=True)

    async def test_cancel_running_run_and_leave_no_result(self):
        run = run_store.create("queue-test", {"status": "queued"})
        queue = PaperRunQueue(max_workers=1)
        started = asyncio.Event()

        async def execute():
            started.set()
            await asyncio.Event().wait()
            return {"status": "completed", "sections": {"title": "never"}}

        await queue.submit("queue-test", run["run_id"], execute)
        await asyncio.wait_for(started.wait(), timeout=1)
        self.assertEqual(run_store.get("queue-test", run["run_id"])["status"], "running")

        await queue.cancel("queue-test", run["run_id"])
        for _ in range(20):
            if run_store.get("queue-test", run["run_id"])["status"] == "cancelled":
                break
            await asyncio.sleep(0.01)

        self.assertEqual(run_store.get("queue-test", run["run_id"])["status"], "cancelled")
        self.assertIsNone(queue.result(run["run_id"]))
        await queue.stop()

    async def test_startup_recovery_marks_incomplete_run_interrupted(self):
        run = run_store.create("queue-test", {"status": "queued"})
        self.assertEqual(run_store.recover_incomplete(), 1)
        recovered = run_store.get("queue-test", run["run_id"])
        self.assertEqual(recovered["status"], "interrupted")
        self.assertIn("yeniden başlatıldığı", recovered["error"])

    async def test_retries_only_when_executor_marks_failure_retryable(self):
        run = run_store.create("queue-test", {"status": "queued"})
        queue = PaperRunQueue(max_workers=1, max_retries=1, retry_delay_seconds=0)
        calls = 0

        async def execute():
            nonlocal calls
            calls += 1
            if calls == 1:
                return {
                    "status": "failed", "sections": {},
                    "retryable_sections": ["introduction"],
                }
            return {"status": "completed", "sections": {"introduction": "ok"}}

        await queue.submit("queue-test", run["run_id"], execute)
        for _ in range(30):
            if run_store.get("queue-test", run["run_id"])["status"] == "completed":
                break
            await asyncio.sleep(0.01)

        saved = run_store.get("queue-test", run["run_id"])
        self.assertEqual(calls, 2)
        self.assertEqual(saved["status"], "completed")
        self.assertEqual(saved["attempts"], 2)
        self.assertEqual(saved["completed_sections"], ["introduction"])
        await queue.stop()
