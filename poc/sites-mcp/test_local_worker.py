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
    run_provider,
    verify_provider_login,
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
        self.assertEqual(run_provider(self.spec(), 90), {"status": "model_call_failed"})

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
        result = run_provider(spec, 90)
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
    @patch.object(local_worker, "run_provider")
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

    @patch.object(local_worker.subprocess, "run")
    def test_claude_uses_only_original_input_and_preserves_requested_vs_reported_effort(self, spawn):
        spec = {**self.spec(), "provider": "claude", "model": "claude-sonnet-5-5", "web_search": True}
        spawn.return_value = Mock(returncode=0, stdout=json.dumps({
            "status": "b_complete", "answer": "synthetic answer", "citations": [],
            "sources": [{"url": "https://docs.python.org/3/library/asyncio.html"}],
            "metadata": {"model": "claude-sonnet-5-5", "requested_effort": "medium",
                         "reported_effort": None, "web_search": True,
                         "web_calls": [{"action": "WebSearch", "status": "completed", "sources": [
                             {"url": "https://docs.python.org/3/library/asyncio.html", "title": "asyncio"},
                         ]}],
                         "output_tokens": 7, "elapsed_seconds": 0.5, "auth_method": "claude.ai",
                         "subscription_plan": "pro", "sdk_version": "0.2.192", "sdk_duration_ms": 400},
        }))
        with patch.dict(local_worker.os.environ, {"ANTHROPIC_API_KEY": "excluded", "CLAUDE_CODE_OAUTH_TOKEN": "excluded"}):
            result = run_provider(spec, 90)
        call_args = spawn.call_args.kwargs
        request = json.loads(call_args["input"])
        self.assertEqual(json.loads(request["prompt"]), {"question": spec["question"], "context": ""})
        self.assertEqual(request["provider"], "claude")
        self.assertNotIn("ANTHROPIC_API_KEY", call_args["env"])
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", call_args["env"])
        self.assertEqual(result["metadata"]["provider"], "claude")
        self.assertEqual(result["metadata"]["auth_method"], "claude.ai")
        self.assertEqual(result["metadata"]["requested_effort"], "medium")
        self.assertIsNone(result["metadata"]["reported_effort"])
        self.assertEqual(result["metadata"]["web_calls"], 1)
        self.assertTrue(result["metadata"]["web_evidence"]["search_performed"])
        self.assertFalse(result["metadata"]["web_evidence"]["page_fetch_performed"])
        self.assertEqual(result["metadata"]["web_evidence"]["claim_status"], "not_verified_by_worker")
        self.assertEqual(len(result["sources"]), 1)
        self.assertIn("search_result", result["sources"][0]["evidence"])

    @patch.object(local_worker.subprocess, "run")
    def test_provider_failures_and_malformed_replies_do_not_escape_worker(self, spawn):
        cases = [({"status": status}, status) for status in (
            "authentication_failed", "usage_limit", "timeout", "web_search_failed",
        )]
        cases.extend([
            ({"status": []}, "model_call_failed"),
            ({"status": "b_complete", "answer": "answer"}, "model_call_failed"),
            ({"status": "b_complete", "answer": " ", "metadata": {}}, "incomplete_response"),
            ({"status": "b_complete", "answer": "answer", "metadata": {"model": "wrong-model"},
              "citations": [], "sources": []}, "model_mismatch"),
        ])
        for response, status in cases:
            with self.subTest(response=response):
                spawn.reset_mock()
                spawn.return_value = Mock(returncode=0, stdout=json.dumps(response))
                self.assertEqual(run_provider(self.spec(), 90), {"status": status})
                spawn.assert_called_once()

    @patch.object(local_worker.subprocess, "run")
    def test_preflight_routes_providers_and_rejects_unknown(self, spawn):
        spawn.return_value = Mock(returncode=0)
        verify_provider_login("gpt")
        verify_provider_login("claude")
        commands = [request.args[0][1:] for request in spawn.call_args_list]
        self.assertTrue(commands[0][0].endswith("siwc_probe.py"))
        self.assertEqual(commands[0][1], "models")
        self.assertTrue(commands[1][0].endswith("claude_probe.py"))
        self.assertEqual(commands[1][1], "status")
        with self.assertRaisesRegex(WorkerError, "unsupported_provider"):
            verify_provider_login("unknown")
        spawn.return_value.returncode = 1
        with self.assertRaisesRegex(WorkerError, "claude_auth_check_failed"):
            verify_provider_login("claude")
        self.assertEqual(spawn.call_count, 3)

    @patch.object(local_worker, "run_provider")
    def test_disabled_and_unknown_provider_never_execute(self, invoke):
        gpt_only = SiteClient("test-service-secret", "a" * 64, gpt_enabled=True)
        claude_only = SiteClient("test-service-secret", "a" * 64, claude_enabled=True)
        self.assertNotIn("X-CrossCheck-Claude-Enabled", gpt_only._headers)
        self.assertNotIn("X-CrossCheck-GPT-Enabled", claude_only._headers)
        claude = {**self.spec(), "provider": "claude", "model": "claude-sonnet-5-5"}
        job = {"job_id": str(uuid4()), "kind": "crosscheck", "seconds_remaining": 100}
        for client, data in ((gpt_only, claude), (claude_only, self.spec()), (claude_only, {**claude, "provider": "other"})):
            with self.assertRaisesRegex(WorkerError, "invalid_job"):
                process(client, {**job, "input": data})
        invoke.assert_not_called()


if __name__ == "__main__":
    unittest.main()
