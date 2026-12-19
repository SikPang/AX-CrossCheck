import asyncio
import os
import signal
import sys
from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4

import pytest

from app.application.orchestrator import Orchestrator
from app.domain.enums import Provider, ProviderErrorCode
from app.domain.models import ProviderOptions, ProviderResult, VerifiedJobInput
from app.providers import claude
from app.providers.claude import MAX_RESULT_BYTES, ClaudeProvider

pytestmark = pytest.mark.asyncio(loop_scope="function")


@pytest.fixture
def job() -> VerifiedJobInput:
    return VerifiedJobInput(
        job_id=uuid4(),
        question="  합성 질문\r\n😀  ",
        context="",
        options=ProviderOptions(provider=Provider.CLAUDE, model="claude-sonnet-5-5"),
        timeout_seconds=3,
    )


@dataclass
class FakeStdin:
    payload: bytes = b""
    closed: bool = False

    def write(self, data: bytes) -> None:
        assert not self.closed
        self.payload += data

    def close(self) -> None:
        self.closed = True


@dataclass
class FakeProcess:
    pid: int = 12345
    stdin: FakeStdin = field(default_factory=FakeStdin)
    stdout: asyncio.StreamReader = field(default_factory=asyncio.StreamReader)
    returncode: int | None = None
    exited: asyncio.Event = field(default_factory=asyncio.Event)
    waiting: asyncio.Event = field(default_factory=asyncio.Event)

    async def wait(self) -> int:
        self.waiting.set()
        await self.exited.wait()
        assert self.returncode is not None
        return self.returncode

    def exit(self, returncode: int = 0) -> None:
        self.returncode = returncode
        if not self.stdout.at_eof():
            self.stdout.feed_eof()
        self.exited.set()


def arrange_process(
    monkeypatch: pytest.MonkeyPatch,
    process: FakeProcess,
    spawn_gate: asyncio.Event | None = None,
) -> tuple[asyncio.Event, list[dict], list[tuple[int, int]]]:
    spawn_started = asyncio.Event()
    launches = []
    signals = []

    async def spawn(*args: str, **kwargs: object) -> FakeProcess:
        launches.append({"args": args, **kwargs})
        spawn_started.set()
        if spawn_gate is not None:
            await spawn_gate.wait()
        return process

    def kill_group(pid: int, sig: int) -> None:
        signals.append((pid, sig))

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    monkeypatch.setattr(os, "killpg", kill_group)
    return spawn_started, launches, signals


def success(job: VerifiedJobInput) -> ProviderResult:
    return ProviderResult(
        outcome="b_complete",
        answer="검증된 합성 응답",
        requested_model=job.options.model,
        reported_model=job.options.model,
        requested_effort=job.options.reasoning_effort,
        duration_seconds=0.1,
    )


async def test_provider_uses_isolated_runtime_and_preserves_question(
    monkeypatch, tmp_path, job
):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "synthetic")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-poc"))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "untrusted"))
    profile = tmp_path / "claude"
    process = FakeProcess()
    process.stdout.feed_data(success(job).model_dump_json().encode())
    process.exit()
    _, launches, signals = arrange_process(monkeypatch, process)

    provider = ClaudeProvider(profile, usage_credits_disabled=True)
    assert await Orchestrator({Provider.CLAUDE: provider}).execute(job) == success(job)
    assert process.stdin.closed
    assert VerifiedJobInput.model_validate_json(process.stdin.payload) == job
    [launch] = launches
    assert launch["args"][1:3] == ("-I", "-c")
    assert launch["args"][-1] == "--usage-credits-disabled"
    assert launch["start_new_session"] is True
    assert launch["stderr"] == asyncio.subprocess.DEVNULL
    assert launch["env"]["CLAUDE_CONFIG_DIR"] == str(profile)
    assert {"ANTHROPIC_API_KEY", "PYTHONPATH"}.isdisjoint(launch["env"])
    assert launch["cwd"] != Path.cwd()
    assert not launch["cwd"].exists()
    assert not signals


async def test_billing_confirmation_is_required_before_spawn(
    monkeypatch, tmp_path, job
):
    _, launches, _ = arrange_process(monkeypatch, FakeProcess())
    result = await ClaudeProvider(tmp_path).execute(job)
    assert result.error_code == ProviderErrorCode.BILLING_BLOCKED
    assert not launches


@pytest.mark.parametrize(
    ("output", "returncode", "code"),
    [
        (b"", 0, ProviderErrorCode.INCOMPLETE_RESPONSE),
        (b"{}", 0, ProviderErrorCode.INCOMPLETE_RESPONSE),
        (b"{}{}", 0, ProviderErrorCode.INCOMPLETE_RESPONSE),
        (b"\xff", 0, ProviderErrorCode.INCOMPLETE_RESPONSE),
        (b" " * (MAX_RESULT_BYTES + 1), 0, ProviderErrorCode.INCOMPLETE_RESPONSE),
        (b"private stderr or output", 3, ProviderErrorCode.MODEL_CALL_FAILED),
    ],
)
async def test_bad_runtime_output_is_a_structured_failure(
    monkeypatch, tmp_path, job, output, returncode, code
):
    process = FakeProcess()
    process.stdout.feed_data(output)
    process.exit(returncode)
    _, _, signals = arrange_process(monkeypatch, process)

    result = await ClaudeProvider(tmp_path, usage_credits_disabled=True).execute(job)

    assert result.error_code == code
    assert result.answer is None
    assert signals == [(process.pid, signal.SIGKILL)]


async def test_stdout_limit_terminates_a_process_before_eof(monkeypatch, tmp_path, job):
    process = FakeProcess()
    process.stdout.feed_data(b"a" * (MAX_RESULT_BYTES + 1))
    signal_sent = asyncio.Event()
    arrange_process(monkeypatch, process)

    def kill_group(pid: int, sig: int) -> None:
        assert (pid, sig) == (process.pid, signal.SIGKILL)
        signal_sent.set()
        process.exit(-sig)

    monkeypatch.setattr(os, "killpg", kill_group)
    result = await ClaudeProvider(tmp_path, usage_credits_disabled=True).execute(job)
    assert signal_sent.is_set()
    assert result.error_code == ProviderErrorCode.INCOMPLETE_RESPONSE


async def test_exact_stdout_limit_is_accepted(monkeypatch, tmp_path, job):
    result = success(job)
    process = FakeProcess()
    process.stdout.feed_data(result.model_dump_json().encode().ljust(MAX_RESULT_BYTES))
    process.exit()
    arrange_process(monkeypatch, process)
    assert (
        await ClaudeProvider(tmp_path, usage_credits_disabled=True).execute(job)
        == result
    )


async def test_spawn_error_maps_to_model_call_failed(monkeypatch, tmp_path, job):
    async def spawn(*args: str, **kwargs: object) -> None:
        raise FileNotFoundError("private path")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    result = await ClaudeProvider(tmp_path, usage_credits_disabled=True).execute(job)
    assert result.error_code == ProviderErrorCode.MODEL_CALL_FAILED


async def test_repeated_cancel_during_spawn_and_reap(monkeypatch, tmp_path, job):
    process = FakeProcess()
    release_spawn = asyncio.Event()
    started, launches, signals = arrange_process(monkeypatch, process, release_spawn)
    task = asyncio.create_task(
        ClaudeProvider(tmp_path, usage_credits_disabled=True).execute(job)
    )

    await started.wait()
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    await asyncio.sleep(0)
    assert not signals
    assert launches[0]["cwd"].is_dir()
    release_spawn.set()
    process.stdout.feed_eof()
    await process.waiting.wait()
    assert signals == [(process.pid, signal.SIGKILL)]
    assert not process.stdin.payload
    assert process.stdin.closed
    task.cancel()
    await asyncio.sleep(0)
    assert not task.done()
    process.exit(-signal.SIGKILL)

    with pytest.raises(asyncio.CancelledError):
        await task
    assert not launches[0]["cwd"].exists()


async def test_cancel_after_runtime_exit_still_terminates_group_holding_stdout(
    monkeypatch, tmp_path, job
):
    process = FakeProcess(returncode=0)
    started, launches, signals = arrange_process(monkeypatch, process)
    task = asyncio.create_task(
        ClaudeProvider(tmp_path, usage_credits_disabled=True).execute(job)
    )
    await started.wait()
    while not process.stdin.closed:
        await asyncio.sleep(0)
    task.cancel()
    while not signals:
        await asyncio.sleep(0)
    assert signals == [(process.pid, signal.SIGKILL)]
    assert not task.done()
    process.exit()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert not launches[0]["cwd"].exists()


@pytest.mark.parametrize("during_spawn", [True, False])
async def test_timeout_reaps_runtime_even_if_spawn_completes_late(
    monkeypatch, tmp_path, job, during_spawn
):
    process = FakeProcess()
    gate = asyncio.Event()
    started, launches, signals = arrange_process(monkeypatch, process, gate)
    job = job.model_copy(update={"timeout_seconds": 0.02})
    if not during_spawn:
        gate.set()
    task = asyncio.create_task(
        ClaudeProvider(tmp_path, usage_credits_disabled=True).execute(job)
    )
    await started.wait()
    await asyncio.sleep(0.04)
    assert not task.done()
    if during_spawn:
        assert not signals
        gate.set()
    while not signals:
        await asyncio.sleep(0)
    process.exit(-signal.SIGKILL)
    result = await task

    assert result.error_code == ProviderErrorCode.TIMEOUT
    assert signals == [(process.pid, signal.SIGKILL)]
    assert not launches[0]["cwd"].exists()


async def test_runtime_entrypoint_round_trip_without_a_valid_profile(tmp_path, job):
    # Start only the Python runtime. The missing profile prevents the bundled CLI from running.
    result = await ClaudeProvider(
        tmp_path / "missing-profile", usage_credits_disabled=True
    ).execute(job)
    assert result.error_code == ProviderErrorCode.AUTHENTICATION_FAILED


async def test_cancel_reaps_synthetic_runtime_with_a_child_holding_stdout(
    monkeypatch, tmp_path, job
):
    ready = tmp_path / "child-ready"
    script = """
import os
import subprocess
import sys
from pathlib import Path

child = subprocess.Popen([sys.executable, "-I", "-c", "import time; time.sleep(3)"])
Path(sys.argv[1]).write_text(f"{os.getpgrp()} {child.pid}")
"""
    monkeypatch.setattr(
        claude, "_RUNTIME_COMMAND", (sys.executable, "-I", "-c", script, str(ready))
    )
    signals = []
    kill_group = os.killpg

    def record_kill(group: int, sig: int) -> None:
        signals.append((group, sig))
        kill_group(group, sig)

    monkeypatch.setattr(os, "killpg", record_kill)
    provider = ClaudeProvider(tmp_path, usage_credits_disabled=True)
    task = asyncio.create_task(provider.execute(job))
    try:
        async with asyncio.timeout(2):
            while not ready.exists() or not ready.stat().st_size:
                await asyncio.sleep(0.01)
        group, child_pid = map(int, ready.read_text().split())
        assert os.getpgid(child_pid) == group
        assert not task.done()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    assert signals == [(group, signal.SIGKILL)]
