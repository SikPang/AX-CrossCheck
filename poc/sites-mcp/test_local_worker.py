import json
import unittest
from io import BytesIO
from subprocess import TimeoutExpired
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError
from uuid import uuid4

import local_worker
from local_worker import (
    SiteClient,
    WorkerError,
    independent_request,
    process,
    run,
    run_gpt,
)


class LocalWorkerTests(unittest.TestCase):
    @patch.object(local_worker, "audit")
    @patch.object(local_worker.time, "sleep")
    def test_invalid_unicode_submission_does_not_stop_polling(self, _sleep, audit):
        site = SiteClient("test-service-secret", "a" * 64)
        site._opener = Mock()
        site.claim = Mock(side_effect=[{**self.job(delay=0), "message": "\ud800"}, None, WorkerError("access_rejected")])
        self.assertEqual(run(site, idle_timeout=20, once=False), 1)
        self.assertEqual(site.claim.call_count, 3)
        site._opener.open.assert_not_called()
        self.assertTrue(any(item.kwargs.get("status") == "invalid_payload" for item in audit.call_args_list))

    @patch.object(local_worker.subprocess, "run")
    def test_invalid_unicode_in_provider_result_returns_model_error(self, spawn):
        spawn.return_value = Mock(returncode=0, stdout=json.dumps({
            "status": "b_complete", "answer": "\ud800", "sources": [], "citations": [],
            "metadata": {"model": "gpt-6.1-sol", "requested_effort": "medium",
                         "reported_effort": "medium", "web_search": False, "web_calls": [],
                         "output_tokens": 1, "elapsed_seconds": 0.5},
        }))
        self.assertEqual(run_gpt(self.spec(), 90), {"status": "model_call_failed"})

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

    def spec(self):
        return {
            "question": "original question", "context": "", "provider": "gpt",
            "model": "gpt-6.1-sol", "reasoning_effort": "medium", "web_search": False,
        }

    @patch.object(local_worker.subprocess, "run")
    def test_provider_stdin_contains_only_independent_context(self, spawn):
        spec = self.spec()
        self.assertIsNone(independent_request({**spec, "context": "A draft marker"}))
        self.assertIsNone(independent_request({**spec, "initial_answer": "A draft marker"}))
        spawn.side_effect = TimeoutExpired("provider", 90)
        result = run_gpt(spec, 90)
        self.assertEqual(result, {"status": "timeout"})
        spawn.assert_called_once()
        params = spawn.call_args.kwargs
        request = json.loads(params["input"])
        self.assertEqual(json.loads(request["prompt"]), {"question": spec["question"], "context": ""})
        self.assertEqual(request["reasoning_effort"], "medium")
        self.assertFalse(request["web_search"])
        self.assertNotIn("OPENAI_API_KEY", params["env"])
        self.assertEqual(params["timeout"], 90)

    @patch.object(local_worker, "audit")
    @patch.object(local_worker, "run_gpt")
    @patch.object(local_worker.time, "sleep")
    def test_gpt_submission_retries_without_repeat_inference(self, _sleep, gpt, _audit):
        client = Mock(gpt_enabled=True)
        client.complete.side_effect = [WorkerError("connection_failed", retryable=True), None]
        gpt.return_value = {"status": "timeout"}
        process(client, {
            "job_id": str(uuid4()), "kind": "crosscheck", "seconds_remaining": 100,
            "input": self.spec(),
        })
        gpt.assert_called_once()
        first, second = [attempt.args[0] for attempt in client.complete.call_args_list]
        self.assertEqual(first["execution_id"], second["execution_id"])
        self.assertEqual(first["result"], {"status": "timeout"})
        self.assertGreaterEqual(first["worker_elapsed_ms"], 0)


if __name__ == "__main__":
    unittest.main()
