"""Run a local echo worker against the private CrossCheck Site."""

import argparse
import getpass
import json
import re
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID, uuid4

SITE = "https://crosscheck-sites-mcp-poc.royalelm256.chatgpt.site"
HTTP_TIMEOUT = 5.0
POLL_SECONDS = 2.0
DELAYS = (0, 10, 30, 60, 120)


class BlockRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class WorkerError(Exception):
    def __init__(self, code, retryable=False):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def audit(event, **fields):
    print(json.dumps({"event": event, "at": utc_now(), **fields}), flush=True)


def valid_uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
    except ValueError:
        return False


class SiteClient:
    def __init__(self, sites_token, worker_token):
        self._headers = {
            "OAI-Sites-Authorization": f"Bearer {sites_token}",
            "X-CrossCheck-Worker-Token": worker_token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        self._opener = build_opener(ProxyHandler({}), BlockRedirects())

    def _post(self, path, payload, timeout=HTTP_TIMEOUT):
        request = Request(
            SITE + path, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=self._headers, method="POST",
        )
        try:
            with self._opener.open(request, timeout=timeout) as response:
                if response.status == 204:
                    return None
                if response.headers.get_content_type() != "application/json":
                    raise WorkerError("unexpected_response")
                result = json.loads(response.read(8192))
        except HTTPError as exc:
            status = exc.code
            exc.close()
            if status in (401, 403) or 300 <= status < 400:
                raise WorkerError("access_rejected") from None
            if status == 409:
                raise WorkerError("result_rejected") from None
            raise WorkerError(f"http_{status}", retryable=status >= 500) from None
        except (URLError, TimeoutError, OSError):
            raise WorkerError("connection_failed", retryable=True) from None
        except (ValueError, UnicodeError):
            raise WorkerError("unexpected_response") from None
        if not isinstance(result, dict):
            raise WorkerError("unexpected_response")
        return result

    def claim(self):
        return self._post("/worker/claim", {})

    def complete(self, result, timeout):
        response = self._post("/worker/complete", result, timeout)
        if response is None or response.get("status") not in ("completed", "already_completed"):
            raise WorkerError("unexpected_response")


def process(client, job):
    job_id = job.get("job_id")
    message = job.get("message")
    delay = job.get("delay_seconds")
    remaining = job.get("seconds_remaining")
    if (
        not valid_uuid(job_id) or not isinstance(message, str) or not 1 <= len(message) <= 256
        or type(delay) is not int or delay not in DELAYS
        or type(remaining) not in (int, float) or not 0 <= remaining <= 142
    ):
        raise WorkerError("invalid_job")
    deadline = time.monotonic() + max(0, remaining - 1)
    if deadline - time.monotonic() <= delay:
        raise WorkerError("job_timeout")
    execution_id = str(uuid4())
    started = utc_now()
    audit("worker_started", job_id=job_id, execution_id=execution_id, delay_seconds=delay)
    time.sleep(delay)
    result = {
        "job_id": job_id, "execution_id": execution_id, "value": message,
        "worker_started_at": started, "worker_finished_at": utc_now(),
    }
    # Retry only delivery of the same receipt. The work itself has already run.
    for attempt in range(3):
        budget = deadline - time.monotonic()
        if budget <= 0:
            raise WorkerError("job_timeout")
        try:
            client.complete(result, timeout=min(HTTP_TIMEOUT, budget))
            audit("worker_submitted", job_id=job_id, execution_id=execution_id)
            return
        except WorkerError as exc:
            if not exc.retryable or attempt == 2:
                raise
            audit("worker_submit_retry", job_id=job_id, execution_id=execution_id, status=exc.code)
            time.sleep(min(0.5 * (attempt + 1), max(0, deadline - time.monotonic())))


def run(client, idle_timeout, once):
    idle_deadline = time.monotonic() + idle_timeout
    backoff = POLL_SECONDS
    connected = False
    while time.monotonic() < idle_deadline:
        try:
            job = client.claim()
        except WorkerError as exc:
            audit("worker_poll_error", status=exc.code)
            if not exc.retryable:
                return 1
            connected = False
            time.sleep(min(backoff, max(0, idle_deadline - time.monotonic())))
            backoff = min(15.0, backoff * 2)
            continue
        if not connected:
            audit("worker_connected")
            connected = True
        backoff = POLL_SECONDS
        if job is None:
            time.sleep(min(POLL_SECONDS, max(0, idle_deadline - time.monotonic())))
            continue
        try:
            process(client, job)
        except WorkerError as exc:
            job_id = job.get("job_id")
            audit("worker_job_error", status=exc.code, job_id=job_id if valid_uuid(job_id) else None)
            if once or exc.code == "access_rejected":
                return 1
        else:
            if once:
                return 0
        idle_deadline = time.monotonic() + idle_timeout
    audit("worker_idle_timeout")
    return 1 if once else 0


def read_credentials(combined):
    if not sys.stdin.isatty():
        raise WorkerError("terminal_required")
    if combined:
        try:
            supplied = json.loads(getpass.getpass("Sites/Worker 자격 증명 JSON (숨김)> "))
            sites_token, worker_token = supplied["sites_token"], supplied["worker_token"]
        except (ValueError, TypeError, KeyError):
            raise WorkerError("invalid_credentials") from None
    else:
        sites_token = getpass.getpass("Sites 서비스 토큰 (숨김)> ")
        worker_token = getpass.getpass("Local Worker 전용 토큰 (숨김)> ")
    if not (
        isinstance(sites_token, str) and re.fullmatch(r"[!-~]{1,4096}", sites_token)
        and isinstance(worker_token, str) and re.fullmatch(r"[0-9a-f]{64}", worker_token)
    ):
        raise WorkerError("invalid_credentials")
    return sites_token, worker_token


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--idle-timeout", type=int, default=300, help="Idle time in seconds (1–900)")
    parser.add_argument("--once", action="store_true", help="Exit after one job")
    parser.add_argument("--credentials-json", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 1 <= args.idle_timeout <= 900:
        parser.error("--idle-timeout must be between 1 and 900")
    try:
        client = SiteClient(*read_credentials(args.credentials_json))
        audit("worker_polling")
        return run(client, args.idle_timeout, args.once)
    except WorkerError as exc:
        audit("worker_error", status=exc.code)
        return 1
    except (KeyboardInterrupt, EOFError):
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
