"""Run the real Local Worker's claim/process loop against a local test pipe."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "sites-mcp"))
import local_worker  # noqa: E402


def exchange(operation, payload=None):
    print(json.dumps({"operation": operation, "payload": payload}), flush=True)
    return json.loads(sys.stdin.readline())


class PipeClient:
    gpt_enabled = True
    claude_enabled = False

    def claim(self):
        return exchange("claim")

    def complete(self, result, timeout):
        if sys.argv[1] == "exit_before_submit":
            raise SystemExit(23)
        status = exchange("complete", result)
        if status == "lost_ack":
            raise local_worker.WorkerError("connection_failed", retryable=True)
        if status not in ("completed", "already_completed"):
            raise local_worker.WorkerError("result_rejected")


def run_mock(data, budget):
    assert budget > 0
    request = local_worker.independent_request(data)
    assert request is not None
    return exchange("infer", request)


if __name__ == "__main__":
    local_worker.run_provider = run_mock
    local_worker.audit = lambda *args, **kwargs: None
    local_worker.POLL_SECONDS = 0.01
    idle_timeout = 0.05 if sys.argv[1] == "restart" else 3
    raise SystemExit(local_worker.run(PipeClient(), idle_timeout, once=True))
