import asyncio
import json
import os
import signal
import sys
import tempfile
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from time import perf_counter

from app.auth.claude import default_claude_config_dir
from app.domain.enums import Provider, ProviderErrorCode
from app.domain.models import ProviderResult, VerifiedJobInput

_BASE_ENV = (
    "HOME",
    "USER",
    "LOGNAME",
    "PATH",
    "SHELL",
    "TMPDIR",
    "TERM",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "__CF_USER_TEXT_ENCODING",
)
MAX_JOB_BYTES = 64 * 1024
MAX_RESULT_BYTES = 1024 * 1024

# Import the trusted package from an isolated Python process with an empty cwd.
_RUNTIME_COMMAND = (
    sys.executable,
    "-I",
    "-c",
    (
        "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
        "runpy.run_module('app.providers.claude_runtime', run_name='__main__')"
    ),
    str(Path(__file__).resolve().parents[2]),
)


class ClaudeProvider:
    def __init__(
        self, config_dir: Path | None = None, *, usage_credits_disabled: bool = False
    ) -> None:
        self._config_dir = (config_dir or default_claude_config_dir()).absolute()
        self._usage_credits_disabled = usage_credits_disabled

    async def execute(self, job: VerifiedJobInput) -> ProviderResult:
        started = perf_counter()
        if job.options.provider != Provider.CLAUDE:
            return failure_result(job, ProviderErrorCode.UNSUPPORTED_MODEL, started)
        if self._usage_credits_disabled is not True:
            return failure_result(job, ProviderErrorCode.BILLING_BLOCKED, started)

        try:
            with tempfile.TemporaryDirectory(prefix="crosscheck-claude-") as directory:
                return await self._run(job, Path(directory), started)
        except TimeoutError:
            return failure_result(job, ProviderErrorCode.TIMEOUT, started)
        except (ValueError, RecursionError):
            return failure_result(job, ProviderErrorCode.INCOMPLETE_RESPONSE, started)
        except OSError:
            return failure_result(job, ProviderErrorCode.MODEL_CALL_FAILED, started)

    async def _run(
        self, job: VerifiedJobInput, work_dir: Path, started: float
    ) -> ProviderResult:
        payload = job.model_dump_json().encode("utf-8")
        deadline = started + job.timeout_seconds
        remaining = deadline - perf_counter()
        if remaining <= 0:
            raise TimeoutError
        # Retain the spawn task so cancellation cannot lose ownership of a new child.
        spawn = asyncio.create_task(
            asyncio.create_subprocess_exec(
                *_RUNTIME_COMMAND,
                "--usage-credits-disabled",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env=build_claude_env(os.environ, self._config_dir),
                cwd=work_dir,
                start_new_session=True,
            )
        )
        output = None
        complete = False
        try:
            async with asyncio.timeout(remaining):
                process = await asyncio.shield(spawn)
                output = asyncio.create_task(
                    read_process_output(process, MAX_RESULT_BYTES, payload)
                )
                stdout = await asyncio.shield(output)
                if perf_counter() >= deadline:
                    raise TimeoutError
                if process.returncode != 0:
                    return failure_result(
                        job, ProviderErrorCode.MODEL_CALL_FAILED, started
                    )
                result = ProviderResult.model_validate(load_json(stdout))
                complete = True
                return result
        finally:
            if not complete:
                await _finish_cleanup(asyncio.create_task(_stop_runtime(spawn, output)))


async def _stop_runtime(
    spawn: asyncio.Task[asyncio.subprocess.Process], output: asyncio.Task[bytes] | None
) -> None:
    try:
        process = await spawn
    except OSError:
        return

    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    if output is not None:
        output.cancel()
        with suppress(asyncio.CancelledError, OSError, ValueError):
            await output
    if process.stdin is not None:
        process.stdin.close()
    if process.stdout is not None:
        while await process.stdout.read(65536):
            pass
    await process.wait()


async def _finish_cleanup(cleanup: asyncio.Task[None]) -> None:
    interrupted = None
    while not cleanup.done():
        try:
            await asyncio.wait({cleanup})
        except asyncio.CancelledError as error:
            # Cleanup owns the process until it has been reaped.
            interrupted = error
    if interrupted is not None:
        if not cleanup.cancelled():
            cleanup.exception()
        raise interrupted
    cleanup.result()


async def read_process_output(
    process: asyncio.subprocess.Process, limit: int, payload: bytes | None = None
) -> bytes:
    if payload is not None:
        assert process.stdin is not None
        process.stdin.write(payload)
        process.stdin.close()
    assert process.stdout is not None
    try:
        await process.stdout.readexactly(limit + 1)
    except asyncio.IncompleteReadError as error:
        await process.wait()
        return error.partial
    raise ValueError("Claude subprocess output exceeds its limit")


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _invalid_json_constant(value: str) -> None:
    raise ValueError("Invalid JSON constant")


def load_json(data: bytes) -> object:
    return json.loads(
        data.decode("utf-8"),
        object_pairs_hook=_unique_json_object,
        parse_constant=_invalid_json_constant,
    )


def failure_result(
    job: VerifiedJobInput, code: ProviderErrorCode, started: float
) -> ProviderResult:
    return ProviderResult(
        outcome=code,
        error_code=code,
        requested_model=job.options.model,
        requested_effort=job.options.reasoning_effort,
        duration_seconds=perf_counter() - started,
    )


def build_claude_env(source: Mapping[str, str], config_dir: Path) -> dict[str, str]:
    return {key: source[key] for key in _BASE_ENV if key in source} | {
        "CLAUDE_CONFIG_DIR": str(config_dir),
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
        "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_DISABLE_FAST_MODE": "1",
        "CLAUDE_CODE_SAFE_MODE": "1",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    }
