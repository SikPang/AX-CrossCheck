import asyncio
import io
import json
import os
import sys
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from claude_agent_sdk import (
    AssistantMessage,
    CLIJSONDecodeError,
    Message,
    ProcessError,
    ResultError,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from claude_agent_sdk.types import RateLimitEvent, RateLimitInfo, ServerToolUseBlock

from app.auth.claude import default_claude_config_dir, validate_claude_profile
from app.domain.enums import Provider, ProviderErrorCode, ReasoningEffort
from app.domain.models import ProviderOptions, ProviderResult, VerifiedJobInput
from app.providers import claude_runtime as runtime
from app.providers.claude import MAX_JOB_BYTES, MAX_RESULT_BYTES, build_claude_env

MODEL = "claude-sonnet-5-5"
SESSION = "synthetic-session"
FETCH_URL = "https://docs.python.org/3/"
SEARCH_URL = "https://example.org/source"
AUTH_STATUS = {
    "loggedIn": True,
    "authMethod": "claude.ai",
    "apiProvider": "firstParty",
    "subscriptionType": "max",
}
pytestmark = pytest.mark.asyncio(loop_scope="function")


@pytest.fixture
def job() -> VerifiedJobInput:
    return VerifiedJobInput(
        job_id=uuid4(),
        question="  합성 질문\n",
        context="",
        options=ProviderOptions(
            provider=Provider.CLAUDE, model=MODEL, reasoning_effort=ReasoningEffort.HIGH
        ),
        timeout_seconds=4,
    )


def web_job(job: VerifiedJobInput) -> VerifiedJobInput:
    return job.model_copy(
        update={"options": job.options.model_copy(update={"web_search": True})}
    )


def init(*, web: bool = False, **overrides: object) -> SystemMessage:
    return SystemMessage(
        subtype="init",
        data={
            "apiKeySource": "none",
            "session_id": SESSION,
            "tools": ["WebFetch", "WebSearch"] if web else [],
            "mcp_servers": [],
            "skills": [],
            "plugins": [],
            "permissionMode": "dontAsk",
        }
        | overrides,
    )


def complete(**overrides: object) -> ResultMessage:
    base = ResultMessage(
        subtype="success",
        duration_ms=12,
        duration_api_ms=10,
        is_error=False,
        num_turns=1,
        session_id=SESSION,
        result="  합성 최종 답변\n",
        terminal_reason="completed",
        stop_reason="end_turn",
    )
    return replace(base, **overrides)


async def stream(*messages: Message) -> AsyncIterator[Message]:
    for message in messages:
        yield message


def search_pair() -> tuple[AssistantMessage, UserMessage]:
    return (
        AssistantMessage(
            [ToolUseBlock("search", "WebSearch", {"query": "synthetic"})], MODEL
        ),
        UserMessage(
            [ToolResultBlock("search")],
            tool_use_result={
                "results": [{"content": [{"url": SEARCH_URL, "title": "Synthetic"}]}]
            },
        ),
    )


def fetch_pair(
    url: str = FETCH_URL, returned_url: str = FETCH_URL
) -> tuple[AssistantMessage, UserMessage]:
    return (
        AssistantMessage([ToolUseBlock("fetch", "WebFetch", {"url": url})], MODEL),
        UserMessage(
            [ToolResultBlock("fetch")],
            tool_use_result={
                "url": returned_url,
                "code": 200,
                "result": "Synthetic page summary",
            },
        ),
    )


def install_auth_process(
    monkeypatch, *, payload: bytes | None = None, exit_code: int = 0
):
    calls = []

    async def wait() -> int:
        return exit_code

    async def spawn(*args: str, **kwargs: object):
        calls.append((args, kwargs))
        stdout = asyncio.StreamReader()
        stdout.feed_data(
            payload if payload is not None else json.dumps(AUTH_STATUS).encode()
        )
        stdout.feed_eof()
        return SimpleNamespace(stdout=stdout, wait=wait, returncode=exit_code)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    return calls


@pytest.fixture
def isolated_profile(monkeypatch, tmp_path) -> Path:
    monkeypatch.setenv("HOME", str(tmp_path))
    profile = default_claude_config_dir()
    profile.mkdir(mode=0o700, parents=True)
    monkeypatch.setattr(
        runtime, "os", SimpleNamespace(environ=build_claude_env(os.environ, profile))
    )
    return profile


def forbid_sdk(monkeypatch) -> None:
    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("SDK must not be opened")

    monkeypatch.setattr(runtime, "ClaudeSDKClient", unexpected)


@pytest.mark.parametrize(
    ("payload", "exit_code"),
    [
        (json.dumps(AUTH_STATUS | {"loggedIn": 1}).encode(), 0),
        (json.dumps(AUTH_STATUS | {"loggedIn": False}).encode(), 0),
        (json.dumps(AUTH_STATUS | {"authMethod": "api_key"}).encode(), 0),
        (json.dumps(AUTH_STATUS | {"authMethod": "oauth_token"}).encode(), 0),
        (json.dumps(AUTH_STATUS | {"apiProvider": "bedrock"}).encode(), 0),
        (json.dumps(AUTH_STATUS | {"subscriptionType": "free"}).encode(), 0),
        (json.dumps(AUTH_STATUS | {"subscriptionType": "team"}).encode(), 0),
        (json.dumps(AUTH_STATUS | {"configDirectory": "/other/profile"}).encode(), 0),
        (json.dumps(AUTH_STATUS).replace("{", '{"loggedIn": false,', 1).encode(), 0),
        (b"unstructured", 0),
        (b" " * (runtime.MAX_AUTH_STATUS_BYTES + 1), 0),
        (None, 1),
    ],
)
async def test_auth_rejects_unverified_subscription_before_sdk(
    monkeypatch, tmp_path, job, isolated_profile, payload, exit_code
):
    [work_dir, cli] = [tmp_path / "job", tmp_path / "bundled-cli"]
    calls = install_auth_process(monkeypatch, payload=payload, exit_code=exit_code)
    forbid_sdk(monkeypatch)

    result = await runtime.execute_sdk_job(
        job, cli, work_dir, usage_credits_disabled=True
    )

    assert result.error_code == ProviderErrorCode.AUTHENTICATION_FAILED
    [(args, kwargs)] = calls
    assert args == (str(cli), "auth", "status")
    assert kwargs["cwd"] == work_dir
    assert kwargs["stdin"] == kwargs["stderr"] == asyncio.subprocess.DEVNULL
    assert kwargs["env"]["CLAUDE_CONFIG_DIR"] == str(isolated_profile)
    assert not kwargs.get("start_new_session")


@pytest.mark.parametrize(
    "entry", ["missing", "permissive", "file", "alias", "poc", "poc-child", "default"]
)
async def test_profile_requires_private_separate_directory(
    monkeypatch, tmp_path, entry
):
    monkeypatch.setenv("HOME", str(tmp_path))
    production = default_claude_config_dir()
    production.mkdir(mode=0o700, parents=True)
    poc = production.with_name("claude-poc")
    poc.mkdir(mode=0o700)
    (poc / "child").mkdir(mode=0o700)
    (tmp_path / ".claude").mkdir(mode=0o700)
    (tmp_path / "permissive").mkdir(mode=0o755)
    (tmp_path / "file").touch()
    (tmp_path / "alias").symlink_to(production, target_is_directory=True)
    path = {
        "poc": poc,
        "poc-child": poc / "child",
        "default": tmp_path / ".claude",
    }.get(entry, tmp_path / entry)

    validate_claude_profile(production)
    with pytest.raises((ValueError, FileNotFoundError)):
        validate_claude_profile(path)


async def test_dirty_runtime_never_spawns_auth_or_sdk(
    monkeypatch, tmp_path, job, isolated_profile
):
    monkeypatch.setitem(runtime.os.environ, "ANTHROPIC_API_KEY", "synthetic")
    calls = install_auth_process(monkeypatch)
    forbid_sdk(monkeypatch)

    result = await runtime.execute_sdk_job(
        job, tmp_path / "bundled-cli", tmp_path, usage_credits_disabled=True
    )

    assert result.error_code == ProviderErrorCode.AUTHENTICATION_FAILED
    assert not calls


async def test_sdk_job_requires_billing_confirmation(monkeypatch, tmp_path, job):
    calls = install_auth_process(monkeypatch)
    forbid_sdk(monkeypatch)
    result = await runtime.execute_sdk_job(job, tmp_path / "bundled-cli", tmp_path)
    assert result.error_code == ProviderErrorCode.BILLING_BLOCKED
    assert not calls


@pytest.mark.parametrize(
    ("catalog", "expected"),
    [
        ({"models": [{"value": MODEL, "supportedEffortLevels": ["high"]}]}, None),
        (
            {
                "models": [
                    {
                        "value": "sonnet",
                        "resolvedModel": MODEL,
                        "supportedEffortLevels": ["high"],
                    }
                ]
            },
            None,
        ),
        ({"models": [{"value": "other"}]}, ProviderErrorCode.UNSUPPORTED_MODEL),
        (
            {"models": [{"value": MODEL, "supportsEffort": False}]},
            ProviderErrorCode.UNSUPPORTED_EFFORT,
        ),
        (
            {"models": [{"value": MODEL, "supportedEffortLevels": ["low"]}]},
            ProviderErrorCode.UNSUPPORTED_EFFORT,
        ),
        (
            {"models": [{"value": MODEL, "supportedEffortLevels": [7]}]},
            ProviderErrorCode.INCOMPLETE_RESPONSE,
        ),
        ({"models": [{}]}, ProviderErrorCode.INCOMPLETE_RESPONSE),
        ({"models": []}, ProviderErrorCode.INCOMPLETE_RESPONSE),
        (None, ProviderErrorCode.INCOMPLETE_RESPONSE),
    ],
)
async def test_sdk_catalog_is_checked_before_the_question(
    monkeypatch, tmp_path, job, isolated_profile, catalog, expected
):
    auth_calls = install_auth_process(monkeypatch)
    lifecycle = []

    class Client:
        def __init__(self, *, options):
            assert len(auth_calls) == 1
            assert options.cwd == str(tmp_path)
            assert options.cli_path == str(tmp_path / "bundled-cli")
            lifecycle.append("sdk constructed")

        async def __aenter__(self):
            return self

        async def get_server_info(self):
            lifecycle.append("catalog")
            return catalog

        async def query(self, question):
            lifecycle.append(question)

        async def receive_response(self):
            try:
                yield init(cwd=str(tmp_path))
                yield AssistantMessage([TextBlock("synthetic")], MODEL)
                yield complete()
            finally:
                lifecycle.append("stream closed")

        async def __aexit__(self, *exc):
            lifecycle.append("sdk closed")

    monkeypatch.setattr(runtime, "ClaudeSDKClient", Client)
    result = await runtime.execute_sdk_job(
        job, tmp_path / "bundled-cli", tmp_path, usage_credits_disabled=True
    )
    assert result.error_code == expected
    delivered = [job.question, "stream closed"] if expected is None else []
    assert lifecycle == ["sdk constructed", "catalog", *delivered, "sdk closed"]


@pytest.mark.parametrize(
    ("messages", "expected"),
    [
        ([], ProviderErrorCode.INCOMPLETE_RESPONSE),
        ([init()], ProviderErrorCode.INCOMPLETE_RESPONSE),
        (
            [AssistantMessage([TextBlock("partial")], MODEL), init(), complete()],
            ProviderErrorCode.INCOMPLETE_RESPONSE,
        ),
        ([init(), init(), complete()], ProviderErrorCode.INCOMPLETE_RESPONSE),
        ([init(), complete(), complete()], ProviderErrorCode.INCOMPLETE_RESPONSE),
        ([init(), complete(session_id="other")], ProviderErrorCode.INCOMPLETE_RESPONSE),
        (
            [init(), AssistantMessage([], MODEL, session_id="other")],
            ProviderErrorCode.INCOMPLETE_RESPONSE,
        ),
        (
            [init(apiKeySource="ANTHROPIC_API_KEY")],
            ProviderErrorCode.AUTHENTICATION_FAILED,
        ),
        ([init(fast_mode_state="on")], ProviderErrorCode.BILLING_BLOCKED),
        ([init(tools=["Bash"])], ProviderErrorCode.WEB_SEARCH_FAILED),
        (
            [init(mcp_servers=[{"name": "external"}])],
            ProviderErrorCode.WEB_SEARCH_FAILED,
        ),
        ([init(skills=["unexpected"])], ProviderErrorCode.WEB_SEARCH_FAILED),
        ([init(plugins=[{"name": "unexpected"}])], ProviderErrorCode.WEB_SEARCH_FAILED),
        (
            [init(effort="high", effortLevel="low")],
            ProviderErrorCode.REASONING_EFFORT_MISMATCH,
        ),
        ([init(effort="unknown")], ProviderErrorCode.REASONING_EFFORT_MISMATCH),
        (
            [init(), complete(terminal_reason="aborted_streaming")],
            ProviderErrorCode.INCOMPLETE_RESPONSE,
        ),
        (
            [init(), complete(stop_reason="max_tokens")],
            ProviderErrorCode.INCOMPLETE_RESPONSE,
        ),
        (
            [init(), complete(origin={"kind": "channel"})],
            ProviderErrorCode.INCOMPLETE_RESPONSE,
        ),
        (
            [init(), complete(is_error=True, api_error_status=401)],
            ProviderErrorCode.AUTHENTICATION_FAILED,
        ),
        ([init(), complete(api_error_status=429)], ProviderErrorCode.USAGE_LIMIT),
        (
            [init(), complete(is_error=True, api_error_status=504)],
            ProviderErrorCode.TIMEOUT,
        ),
        (
            [init(), complete(is_error=True, api_error_status=402)],
            ProviderErrorCode.BILLING_BLOCKED,
        ),
        (
            [init(), complete(subtype="error_max_turns")],
            ProviderErrorCode.INCOMPLETE_RESPONSE,
        ),
        (
            [init(), complete(subtype="error_max_budget_usd")],
            ProviderErrorCode.BILLING_BLOCKED,
        ),
        (
            [init(), AssistantMessage([], MODEL, error="rate_limit")],
            ProviderErrorCode.USAGE_LIMIT,
        ),
        (
            [init(), AssistantMessage([], MODEL, error="billing_error")],
            ProviderErrorCode.BILLING_BLOCKED,
        ),
        (
            [init(), AssistantMessage([], MODEL, error="authentication_failed")],
            ProviderErrorCode.AUTHENTICATION_FAILED,
        ),
        (
            [init(), AssistantMessage([], MODEL, error="server_error")],
            ProviderErrorCode.MODEL_CALL_FAILED,
        ),
        (
            [init(), RateLimitEvent(RateLimitInfo("rejected"), "id", SESSION)],
            ProviderErrorCode.USAGE_LIMIT,
        ),
        (
            [
                init(),
                RateLimitEvent(
                    RateLimitInfo("allowed", raw={"isUsingOverage": True}),
                    "id",
                    SESSION,
                ),
            ],
            ProviderErrorCode.BILLING_BLOCKED,
        ),
    ],
)
async def test_invalid_sdk_lifecycle_is_rejected(job, messages, expected):
    with pytest.raises(runtime.ClaudeRuntimeError) as error:
        await runtime.collect_sdk_response(job, stream(*messages))
    assert error.value.code == expected


@pytest.mark.parametrize(
    ("exception", "expected"),
    [
        (
            ResultError("private", {"api_error_status": 403}),
            ProviderErrorCode.AUTHENTICATION_FAILED,
        ),
        (
            ResultError("private", {"api_error_status": 402}),
            ProviderErrorCode.BILLING_BLOCKED,
        ),
        (
            ResultError("private", {"api_error_status": 429}),
            ProviderErrorCode.USAGE_LIMIT,
        ),
        (
            CLIJSONDecodeError("private", ValueError()),
            ProviderErrorCode.INCOMPLETE_RESPONSE,
        ),
        (ProcessError("private", exit_code=1), ProviderErrorCode.MODEL_CALL_FAILED),
        (TimeoutError(), ProviderErrorCode.TIMEOUT),
    ],
)
async def test_sdk_exceptions_preserve_only_structured_error(
    monkeypatch, tmp_path, job, isolated_profile, exception, expected
):
    install_auth_process(monkeypatch)

    def failed(*args: object, **kwargs: object):
        raise exception

    monkeypatch.setattr(runtime, "ClaudeSDKClient", failed)
    result = await runtime.execute_sdk_job(
        job, tmp_path / "bundled-cli", tmp_path, usage_credits_disabled=True
    )
    assert result.error_code == expected
    assert "private" not in result.model_dump_json()


@pytest.mark.parametrize(
    ("model", "effort", "expected"),
    [
        (MODEL, None, None),
        (MODEL, "high", None),
        ("fallback-model", "high", ProviderErrorCode.MODEL_MISMATCH),
        (MODEL, "low", ProviderErrorCode.REASONING_EFFORT_MISMATCH),
    ],
)
async def test_result_preserves_actual_model_and_effort(job, model, effort, expected):
    response = await runtime.collect_sdk_response(
        job,
        stream(
            init(effortLevel=effort),
            AssistantMessage([TextBlock(" raw answer ")], model),
            complete(
                result=None, model_usage={model: {"inputTokens": 0, "outputTokens": 2}}
            ),
        ),
    )
    result = runtime.build_provider_result(job, response, 0.4)
    assert result.error_code == expected
    assert result.reported_model == model
    assert result.reported_effort == effort
    assert result.requested_effort is ReasoningEffort.HIGH
    assert result.token_usage is not None and result.token_usage.input_tokens == 0
    assert result.answer == (" raw answer " if expected is None else None)


async def test_verified_search_and_fetch_sources_are_distinct(job):
    job = web_job(job)
    response = await runtime.collect_sdk_response(
        job,
        stream(init(web=True), *search_pair(), *fetch_pair(), complete()),
    )
    result = runtime.build_provider_result(job, response, 0.2)
    assert result.outcome == "b_complete"
    assert result.answer == complete().result
    assert result.evidence.claim_status is None
    assert result.evidence.search_performed is True
    assert result.evidence.page_fetch_performed is True
    assert [(source.url, source.source_type) for source in result.evidence.sources] == [
        (SEARCH_URL, "search_result"),
        (FETCH_URL, "page_target"),
    ]


@pytest.mark.parametrize(
    "messages",
    [
        [AssistantMessage([], MODEL)],
        [search_pair()[0]],
        [*search_pair(), fetch_pair()[0]],
        [
            search_pair()[0],
            UserMessage([ToolResultBlock("search")], tool_use_result={"results": 7}),
        ],
        [fetch_pair()[0], UserMessage([ToolResultBlock("fetch", is_error=True)])],
        list(fetch_pair(returned_url="https://example.org/redirect")),
        [
            fetch_pair()[0],
            UserMessage(
                [ToolResultBlock("fetch")],
                tool_use_result={"url": FETCH_URL, "code": 200, "result": True},
            ),
        ],
    ],
)
async def test_missing_pending_and_failed_web_evidence_do_not_succeed(job, messages):
    job = web_job(job)
    response = await runtime.collect_sdk_response(
        job, stream(init(web=True), *messages, complete())
    )
    result = runtime.build_provider_result(job, response, 0.2)
    assert result.error_code == ProviderErrorCode.WEB_SEARCH_FAILED
    assert result.evidence.claim_status is None


@pytest.mark.parametrize(
    "messages",
    [
        [UserMessage([ToolResultBlock("unknown")])],
        [search_pair()[0], search_pair()[0]],
        [*search_pair(), search_pair()[1]],
        [
            search_pair()[0],
            UserMessage([ToolResultBlock("search"), ToolResultBlock("other")]),
        ],
        [fetch_pair(url="https://docs.python.org.evil.invalid/")[0]],
        [fetch_pair(url="https://fake@docs.python.org/")[0]],
        [fetch_pair(url="https://docs.python.org:8080/")[0]],
        [AssistantMessage([ServerToolUseBlock("srv", "web_fetch", {})], MODEL)],
    ],
)
async def test_unexpected_tool_events_are_rejected(job, messages):
    with pytest.raises(runtime.ClaudeRuntimeError) as error:
        await runtime.collect_sdk_response(
            web_job(job), stream(init(web=True), *messages, complete())
        )
    assert error.value.code == ProviderErrorCode.WEB_SEARCH_FAILED


async def test_web_disabled_rejects_any_tool_use(job):
    with pytest.raises(runtime.ClaudeRuntimeError) as error:
        await runtime.collect_sdk_response(
            job, stream(init(), *search_pair(), complete())
        )
    assert error.value.code == ProviderErrorCode.WEB_SEARCH_FAILED


async def test_web_cannot_fall_back_to_intermediate_text(job):
    with pytest.raises(runtime.ClaudeRuntimeError) as error:
        await runtime.collect_sdk_response(
            web_job(job),
            stream(
                init(web=True),
                AssistantMessage([TextBlock("intermediate")], MODEL),
                *search_pair(),
                complete(result=None),
            ),
        )
    assert error.value.code == ProviderErrorCode.INCOMPLETE_RESPONSE


@pytest.mark.parametrize("payload", [b"{}{}", b"\xff", b" " * (MAX_JOB_BYTES + 1)])
async def test_invalid_runtime_input_fails_without_executing(monkeypatch, payload):
    forbid_sdk(monkeypatch)
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(payload)))
    monkeypatch.setattr(sys, "argv", ["runtime", "--usage-credits-disabled"])
    assert await runtime.main() == 2


@pytest.mark.parametrize("confirmed", [True, False])
async def test_runtime_serializes_single_bounded_result(monkeypatch, job, confirmed):
    stdout = io.BytesIO()
    calls = []

    async def execute(received, cli, directory, *, usage_credits_disabled):
        assert usage_credits_disabled is True
        calls.append((received, cli, directory))
        return ProviderResult(
            outcome="b_complete",
            answer="x" * MAX_RESULT_BYTES,
            requested_model=MODEL,
            requested_effort=job.options.reasoning_effort,
            duration_seconds=0.2,
        )

    monkeypatch.setattr(runtime, "execute_sdk_job", execute)
    monkeypatch.setattr(runtime, "find_bundled_cli", lambda: Path("synthetic"))
    monkeypatch.setattr(
        sys, "stdin", SimpleNamespace(buffer=io.BytesIO(job.model_dump_json().encode()))
    )
    monkeypatch.setattr(sys, "stdout", SimpleNamespace(buffer=stdout))
    monkeypatch.setattr(
        sys,
        "argv",
        ["runtime", "--usage-credits-disabled"] if confirmed else ["runtime"],
    )
    assert await runtime.main() == 0
    result = ProviderResult.model_validate_json(stdout.getvalue())
    if confirmed:
        assert calls == [(job, Path("synthetic"), Path.cwd())]
        assert result.error_code == ProviderErrorCode.INCOMPLETE_RESPONSE
    else:
        assert not calls
        assert result.error_code == ProviderErrorCode.BILLING_BLOCKED
