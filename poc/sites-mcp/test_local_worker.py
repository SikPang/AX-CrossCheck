import unittest
from io import BytesIO
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError
from uuid import uuid4

import local_worker
from local_worker import SiteClient, WorkerError, process, run


class LocalWorkerTests(unittest.TestCase):
    def job(self, delay=10, remaining=30):
        return {
            "job_id": str(uuid4()), "message": "한글 🧪", "delay_seconds": delay,
            "seconds_remaining": remaining,
        }

    @patch.object(local_worker, "audit")
    @patch.object(local_worker.time, "sleep")
    def test_lost_completion_reply_retries_same_receipt_without_reexecution(self, sleep, audit):
        site = Mock()
        site.complete.side_effect = [WorkerError("connection_failed", retryable=True), None]
        job = self.job()
        process(site, job)
        first, second = [attempt.args[0] for attempt in site.complete.call_args_list]
        self.assertEqual(first, second)
        self.assertEqual(first["job_id"], job["job_id"])
        self.assertEqual(first["value"], job["message"])
        self.assertEqual(sleep.call_args_list, [call(10), call(0.5)])
        self.assertNotIn(job["message"], str(audit.call_args_list))

    @patch.object(local_worker, "audit")
    @patch.object(local_worker.time, "sleep")
    def test_wait_matrix(self, sleep, _audit):
        for delay in local_worker.DELAYS:
            with self.subTest(delay=delay):
                sleep.reset_mock()
                site = Mock()
                process(site, self.job(delay=delay, remaining=delay + 20))
                sleep.assert_called_once_with(delay)
                site.complete.assert_called_once()

    def test_expiring_job_is_not_executed(self):
        site = Mock()
        with self.assertRaisesRegex(WorkerError, "job_timeout"):
            process(site, self.job(30, remaining=25))
        site.complete.assert_not_called()

    def test_auth_failure_never_retries(self):
        site = SiteClient("test-service-secret", "a" * 64)
        site._opener = Mock()
        site._opener.open.side_effect = HTTPError(local_worker.SITE, 401, "deny", {}, BytesIO())
        with patch.object(local_worker, "audit") as audit:
            self.assertEqual(run(site, idle_timeout=20, once=True), 1)
        site._opener.open.assert_called_once()
        self.assertEqual(audit.call_args.kwargs["status"], "access_rejected")

    @patch.object(local_worker, "audit")
    @patch.object(local_worker.time, "sleep")
    def test_failed_poll_backs_off_then_recovers(self, sleep, _audit):
        site = Mock()
        job = self.job(delay=0)
        site.claim.side_effect = [WorkerError("connection_failed", retryable=True), job]
        self.assertEqual(run(site, idle_timeout=60, once=True), 0)
        self.assertEqual(site.claim.call_count, 2)
        site.complete.assert_called_once()
        self.assertEqual(sleep.call_args_list, [call(local_worker.POLL_SECONDS), call(0)])


if __name__ == "__main__":
    unittest.main()
