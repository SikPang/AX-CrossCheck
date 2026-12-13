# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["claude-agent-sdk==0.2.192"]
# ///
"""Claude Agent SDK subscription probe with optional public web tools."""

import argparse
import asyncio
import json
import logging
import math
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import aclosing
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path

import claude_agent_sdk
from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    ClaudeSDKError,
    Message,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
    query,
)
from claude_agent_sdk.types import RateLimitEvent, ServerToolUseBlock
from reasoning_case import REASONING_QUESTION
from web_cases import (
    OFFICIAL_DOMAINS,
    WEB_CASES,
    WEB_INSTRUCTIONS,
    Source,
    WebCall,
    report_web,
    source,
)

QUESTION = "Python의 asyncio가 무엇인지 한 문장으로 설명해 줘."
MODEL_ALIAS = "sonnet"
SDK_EFFORTS = ("low", "medium", "high", "xhigh", "max")
WEB_TOOLS = ("WebSearch", "WebFetch")
CONFIG_DIR = Path.home() / ".config" / "crosscheck-ai" / "claude-poc"
PERSONAL_PAID_PLANS = {"pro", "max", "ultra"}
BASE_ENV = (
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


class ProbeError(Exception):
    """Only messages chosen by the probe are printed to the terminal."""

    def __init__(self, message: str, code: str = "model_call_failed") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Answer:
    text: str
    model: str
    sdk_duration_ms: int
    plugin_entries: int | None = None
    reported_effort: str | None = None
    thinking_blocks: int = 0
    output_tokens: int | None = None
    thinking_tokens: int | None = None
    web_calls: tuple[WebCall, ...] = ()
    citations: tuple[Source, ...] = ()


@dataclass(frozen=True)
class ModelOption:
    selector: str
    resolved_model: str | None
    efforts: tuple[str, ...]
    adaptive: bool


def isolated_env(source: Mapping[str, str], config_dir: Path) -> dict[str, str]:
    return {key: source[key] for key in BASE_ENV if key in source} | {
        "CLAUDE_CONFIG_DIR": str(config_dir),
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
        "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_SAFE_MODE": "1",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    }


def bundled_cli() -> Path:
    # The pinned SDK's macOS/Linux wheel ships the official CLI here.
    path = Path(claude_agent_sdk.__file__).parent / "_bundled" / "claude"
    if not path.is_file():
        raise ProbeError("설치된 SDK wheel에 Claude Code 런타임이 없어요.")
    return path


def one_turn_options(
    cli: Path,
    temp_dir: Path,
    *,
    model: str = MODEL_ALIAS,
    effort: str | None = None,
    web: bool = False,
) -> ClaudeAgentOptions:
    return ClaudeAgentOptions(
        cli_path=str(cli),
        cwd=str(temp_dir),
        system_prompt=(
            WEB_INSTRUCTIONS
            + " For requests to search, start with WebSearch. For direct URL lookups, use WebFetch."
            if web
            else "Answer the user's question directly without tools."
        ),
        model=model,
        effort=effort,
        max_turns=4 if web else 1,
        tools=list(WEB_TOOLS) if web else [],
        allowed_tools=(
            [
                "WebSearch",
                *(f"WebFetch(domain:{domain})" for domain in OFFICIAL_DOMAINS),
            ]
            if web
            else []
        ),
        disallowed_tools=["mcp__*"] if web else ["*"],
        permission_mode="dontAsk",
        mcp_servers={},
        strict_mcp_config=True,
        setting_sources=[],
        settings=json.dumps(
            {
                "syncClaudeAiSkills": False,
                "syncClaudeAiPlugins": False,
                "disableAllHooks": True,
            }
        ),
        extra_args={"disable-slash-commands": None},
        skills=[],
        stderr=lambda _line: None,
    )


def sdk_error(status: int | None = None, error: str | None = None) -> ProbeError:
    if status in (401, 403) or error == "authentication_failed":
        return ProbeError(
            "인증 또는 권한 오류예요. 공식 Claude 구독 로그인을 확인하세요.",
            "authentication_failed",
        )
    if status == 429 or error == "rate_limit":
        return ProbeError("Claude 사용량 또는 요청 한도에 도달했어요.", "usage_limit")
    if status == 402 or error == "billing_error":
        return ProbeError("Claude에서 과금 경로 오류를 반환했어요.", "billing_blocked")
    if status in (408, 504):
        return ProbeError("Anthropic 요청 시간이 초과됐어요.", "timeout")
    return ProbeError("Claude SDK 세션을 정상적으로 완료하지 못했어요.")


def web_result(call: WebCall, block: ToolResultBlock, payload: dict | None) -> WebCall:
    if block.is_error:
        return WebCall(call.action, "failed", target=call.target)
    payload = payload or {}
    if call.action == "WebFetch":
        fetched = source(payload.get("url"))
        code = payload.get("code")
        if type(code) is int and not 200 <= code < 300:
            return WebCall(call.action, f"http_{code}", target=call.target)
        if type(code) is int and fetched and payload.get("result"):
            return WebCall(call.action, "completed", (fetched,), fetched)
        return WebCall(call.action, "unverified_result", target=call.target)
    sources = []
    for row in payload.get("results") or []:
        if not isinstance(row, dict):
            continue
        for link in row.get("content") or []:
            if isinstance(link, dict):
                parsed = source(link.get("url"), link.get("title"))
                if parsed:
                    sources.append(parsed)
    return WebCall(
        call.action, "completed" if sources else "no_verified_results", tuple(sources)
    )


async def collect_answer(
    messages: AsyncIterator[Message], *, web: bool = False
) -> Answer:
    session_id = None
    plugin_entries = None
    reported_effort = None
    thinking_blocks = 0
    text_parts: list[str] = []
    models: set[str] = set()
    calls: dict[str, WebCall] = {}
    async with aclosing(messages) as stream:
        async for message in stream:
            if isinstance(message, SystemMessage) and message.subtype == "init":
                if message.data.get("apiKeySource") != "none":
                    raise ProbeError(
                        "SDK 세션에서 API 키가 사용되지 않았음을 확인할 수 없어요."
                    )
                capabilities = {
                    "tools": message.data.get("tools"),
                    "mcp_servers": message.data.get("mcp_servers"),
                    "skills": message.data.get("skills"),
                }
                expected = {
                    "tools": sorted(WEB_TOOLS) if web else [],
                    "mcp_servers": [],
                    "skills": [],
                }
                tools = capabilities["tools"]
                if isinstance(tools, list) and all(
                    isinstance(tool, str) for tool in tools
                ):
                    capabilities["tools"] = sorted(tools)
                if capabilities != expected:
                    counts = ", ".join(
                        f"{key}={len(value) if isinstance(value, list) else '미보고'}"
                        for key, value in capabilities.items()
                    )
                    raise ProbeError(
                        f"초기화 메시지에서 도구·MCP·스킬 격리를 확인하지 못했어요. ({counts})"
                    )
                if session_id or not message.data.get("session_id"):
                    raise ProbeError("새 세션의 초기화 메시지를 확인하지 못했어요.")
                session_id = message.data["session_id"]
                plugins = message.data.get("plugins")
                if isinstance(plugins, list):
                    plugin_entries = len(plugins)
                effort = message.data.get("effort") or message.data.get("effortLevel")
                if effort in SDK_EFFORTS:
                    reported_effort = effort
            elif isinstance(message, RateLimitEvent):
                if message.rate_limit_info.status == "rejected":
                    raise sdk_error(status=429)
            elif isinstance(message, AssistantMessage):
                if message.error:
                    raise sdk_error(error=message.error)
                if not session_id:
                    raise ProbeError("세션 초기화 전에 모델 응답을 받았어요.")
                for block in message.content:
                    if (
                        isinstance(block, ToolUseBlock)
                        and web
                        and block.name in WEB_TOOLS
                    ):
                        calls[block.id] = WebCall(
                            block.name, "pending", target=source(block.input.get("url"))
                        )
                    elif isinstance(block, (ToolUseBlock, ServerToolUseBlock)):
                        raise ProbeError("예상하지 않은 도구 사용 메시지를 받았어요.")
                    if isinstance(block, TextBlock):
                        text_parts.append(block.text)
                        models.add(message.model)
                    if isinstance(block, ThinkingBlock):
                        thinking_blocks += 1
            elif (
                isinstance(message, UserMessage)
                and web
                and isinstance(message.content, list)
            ):
                for block in message.content:
                    if isinstance(block, ToolResultBlock):
                        call = calls.get(block.tool_use_id)
                        if call is None:
                            raise ProbeError(
                                "요청 ID와 일치하지 않는 웹 도구 결과를 받았어요."
                            )
                        calls[block.tool_use_id] = web_result(
                            call, block, message.tool_use_result
                        )
            elif isinstance(message, ResultMessage):
                if message.is_error or message.subtype != "success":
                    raise sdk_error(status=message.api_error_status)
                text = (
                    message.result if web and message.result else "\n".join(text_parts)
                ).strip()
                if not session_id or message.session_id != session_id:
                    raise ProbeError("완료 메시지가 이번 신규 세션과 일치하지 않아요.")
                if message.terminal_reason not in (None, "completed"):
                    raise ProbeError("SDK가 정상 완료 외의 종료 이유를 보고했어요.")
                if not text or len(models) != 1:
                    raise ProbeError(
                        "정상 완료에서 텍스트와 단일 응답 모델을 확인하지 못했어요."
                    )
                model = next(iter(models))
                usage = (message.model_usage or {}).get(model, {})
                citations = (
                    tuple(
                        parsed
                        for title, url in re.findall(
                            r"\[([^\]]+)\]\((https?://[^\s)]+)\)", text
                        )
                        if (parsed := source(url, title)) is not None
                    )
                    if web
                    else ()
                )
                return Answer(
                    text,
                    model,
                    message.duration_ms,
                    plugin_entries,
                    reported_effort,
                    thinking_blocks,
                    usage.get("outputTokens"),
                    usage.get("thinkingTokens"),
                    tuple(calls.values()),
                    citations,
                )
    raise ProbeError(
        "성공 ResultMessage 전에 SDK 메시지 스트림이 종료됐어요.", "incomplete_response"
    )


async def ask(
    options: ClaudeAgentOptions, timeout: float, *, web_case: str | None = None
) -> Answer:
    async with asyncio.timeout(timeout):
        prompt = WEB_CASES[web_case] if web_case else QUESTION
        return await collect_answer(
            query(prompt=prompt, options=options), web=web_case is not None
        )


async def discover_models(client: ClaudeSDKClient) -> dict[str, ModelOption]:
    info = await client.get_server_info() or {}
    models = info.get("models")
    if not isinstance(models, list):
        raise ProbeError("Claude SDK 초기화에서 계정 모델 목록을 받지 못했어요.")
    catalog = {}
    for row in models:
        if not isinstance(row, dict) or not isinstance(row.get("value"), str):
            continue
        levels = row.get("supportedEffortLevels")
        efforts = (
            tuple(level for level in levels if level in SDK_EFFORTS)
            if isinstance(levels, list)
            else ()
        )
        catalog[row["value"]] = ModelOption(
            row["value"],
            row.get("resolvedModel"),
            efforts if row.get("supportsEffort") is not False else (),
            row.get("supportsAdaptiveThinking") is True,
        )
    if not catalog:
        raise ProbeError(
            "Claude SDK가 계정에서 선택할 수 있는 모델을 보고하지 않았어요."
        )
    return catalog


async def lookup_models(options: ClaudeAgentOptions) -> list[ModelOption]:
    async with asyncio.timeout(20), ClaudeSDKClient(options) as client:
        return list((await discover_models(client)).values())


async def ask_with_effort(
    options: ClaudeAgentOptions,
    timeout: float,
    *,
    web_case: str | None = None,
    prompt: str | None = None,
    web_search: bool = False,
) -> tuple[Answer, ModelOption]:
    async with asyncio.timeout(timeout), ClaudeSDKClient(options) as client:
        catalog = await discover_models(client)
        selected = catalog.get(options.model) or next(
            (
                model
                for model in catalog.values()
                if model.resolved_model == options.model
            ),
            None,
        )
        if selected is None:
            raise ProbeError(
                "요청한 모델이 Claude 구독 계정 목록에 없어요.", "unsupported_model"
            )
        if options.effort not in selected.efforts:
            levels = ", ".join(selected.efforts) or "미보고"
            raise ProbeError(
                f"{selected.selector}의 요청 effort는 지원하지 않아요. 허용값: {levels}",
                "unsupported_effort",
            )
        question = (
            prompt
            if prompt is not None
            else (WEB_CASES[web_case] if web_case else REASONING_QUESTION)
        )
        await client.query(question)
        return await collect_answer(
            client.receive_response(), web=web_case is not None or web_search
        ), selected


def check_local_profile() -> None:
    CONFIG_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = CONFIG_DIR.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise ProbeError("PoC 설정 폴더에는 소유자만 접근할 수 있어야 해요.")


def auth_status(cli: Path, cwd: str) -> str:
    command = subprocess.run(
        [str(cli), "auth", "status"],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    try:
        auth = json.loads(command.stdout)
    except ValueError:
        raise ProbeError("Claude의 공식 로그인 상태를 확인하지 못했어요.") from None
    if not isinstance(auth, dict) or command.returncode or not auth.get("loggedIn"):
        raise ProbeError("PoC 전용 프로필에 로그인해야 해요. `login`을 실행하세요.")
    if auth.get("authMethod") != "claude.ai" or auth.get("apiProvider") != "firstParty":
        raise ProbeError(
            "Claude.ai 구독 OAuth 및 Anthropic 직접 경로를 확인하지 못했어요."
        )
    plan = auth.get("subscriptionType")
    if not isinstance(plan, str) or plan not in PERSONAL_PAID_PLANS:
        raise ProbeError(
            "공식 로그인 상태에서 개인용 Pro·Max·Ultra 플랜을 확인하지 못했어요."
        )
    return plan


def login(cli: Path, cwd: str, *, terminal: bool = False) -> None:
    if terminal and not sys.stdin.isatty():
        raise ProbeError("수동 로그인은 본인의 로컬 터미널에서 실행하세요.")
    print(
        "[로그인] 브라우저에서 개인 Claude 계정으로 직접 로그인하세요. (최대 5분)",
        flush=True,
    )
    output = None if terminal else subprocess.DEVNULL
    result = subprocess.run(
        [str(cli), "auth", "login"],
        cwd=cwd,
        stdout=output,
        stderr=output,
        timeout=300,
        check=False,
    )
    if result.returncode:
        raise ProbeError(
            "공식 로그인이 완료되지 않았어요. 실행 가이드에서 수동 로그인 방법을 확인하세요."
        )


def cli_version(cli: Path, cwd: str) -> str:
    info = subprocess.run(
        [str(cli), "--version"],
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    match = re.match(r"\d+\.\d+\.\d+", info.stdout)
    if info.returncode or not match:
        raise ProbeError("번들 Claude Code 런타임 버전을 확인하지 못했어요.")
    return match.group()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    login_command = commands.add_parser("login", help="공식 Claude.ai 구독 로그인 열기")
    login_command.add_argument(
        "--terminal", action="store_true", help="본인 터미널에서 공식 로그인 안내 표시"
    )
    commands.add_parser("status", help="버전과 개인 구독 인증 상태 확인")
    commands.add_parser("models", help="구독 계정이 보고하는 모델과 effort 조회")
    run = commands.add_parser("run", help="PoC 질문 한 번 실행")
    run.add_argument("--timeout", type=float, default=90.0, metavar="SECONDS")
    run.add_argument(
        "--model", default=MODEL_ALIAS, help="Claude 계정 목록의 모델 또는 별칭"
    )
    run.add_argument(
        "--effort",
        choices=SDK_EFFORTS,
        help="SDK effort를 지정하고 PoC 2.1의 공통 문제를 전송",
    )
    run.add_argument(
        "--usage-credits-disabled",
        action="store_true",
        help="Claude의 추가 사용량 크레딧이 꺼졌음을 직접 확인",
    )
    run.add_argument("--web", action="store_true", help="WebSearch와 WebFetch 승인")
    run.add_argument("--web-case", choices=WEB_CASES, help="공개 웹 검증 질문 선택")
    args = parser.parse_args()
    if args.command == "run":
        if args.web_case and not args.web:
            parser.error("--web-case는 --web과 함께 지정하세요.")
        if not args.usage_credits_disabled:
            parser.error(
                "Claude 설정 → 사용량에서 추가 사용량 크레딧을 확인한 뒤 "
                "--usage-credits-disabled를 지정하세요."
            )
        if not math.isfinite(args.timeout) or args.timeout <= 0:
            parser.error("--timeout은 양수 초를 입력하세요.")

    # SDK merges the parent environment into the child's. Filter the standalone
    # Python process once so an inherited credential, gateway, or proxy is excluded.
    env = isolated_env(os.environ, CONFIG_DIR)
    os.environ.clear()
    os.environ.update(env)
    os.umask(0o077)
    logging.getLogger("claude_agent_sdk").setLevel(logging.CRITICAL + 1)
    try:
        check_local_profile()
        cli = bundled_cli()
        with tempfile.TemporaryDirectory(prefix="crosscheck-claude-") as workdir:
            runtime = cli_version(cli, workdir)
            print(
                f"[버전] Agent SDK {version('claude-agent-sdk')} | Claude Code {runtime}",
                flush=True,
            )
            if args.command == "login":
                login(cli, workdir, terminal=args.terminal)
            plan = auth_status(cli, workdir)
            print(f"[인증] claude.ai | firstParty | 개인 플랜 {plan}", flush=True)
            if args.command == "models":
                for model in asyncio.run(
                    lookup_models(one_turn_options(cli, Path(workdir)))
                ):
                    levels = ", ".join(model.efforts) or "미보고"
                    print(
                        f"{model.selector} → {model.resolved_model or '미보고'} | effort: "
                        f"{levels} | adaptive thinking: {'지원' if model.adaptive else '미확인'}"
                    )
            if args.command == "run":
                requested = args.effort
                web_case = (args.web_case or "latest") if args.web else None
                options = one_turn_options(
                    cli, Path(workdir), model=args.model, effort=requested, web=args.web
                )
                selected = None
                print(
                    f"[모델 호출] {args.model} | SDK effort={requested or '생략'}",
                    flush=True,
                )
                start = time.perf_counter()
                try:
                    if requested is None:
                        answer = asyncio.run(
                            ask(options, args.timeout, web_case=web_case)
                        )
                    else:
                        answer, selected = asyncio.run(
                            ask_with_effort(options, args.timeout, web_case=web_case)
                        )
                except (ProbeError, ClaudeSDKError, TimeoutError):
                    if web_case:
                        print(
                            f"[웹 검증 중단] 경과 {time.perf_counter() - start:.2f}초"
                        )
                    raise
                elapsed = time.perf_counter() - start
                plugins = (
                    answer.plugin_entries
                    if answer.plugin_entries is not None
                    else "미보고"
                )
                tool_names = ", ".join(WEB_TOOLS) if web_case else "0개"
                print(f"[초기화] 도구 {tool_names} | MCP·스킬 0개 | 플러그인 {plugins}")
                print(f"[응답] {answer.text}")
                print(
                    f"[완료] ResultMessage: success | 모델 {answer.model} | "
                    f"경과 {elapsed:.2f}s | SDK {answer.sdk_duration_ms}ms"
                )
                if requested is not None:
                    reported = answer.reported_effort or "미보고"
                    output = (
                        answer.output_tokens
                        if answer.output_tokens is not None
                        else "미보고"
                    )
                    thinking = (
                        answer.thinking_tokens
                        if answer.thinking_tokens is not None
                        else "미보고"
                    )
                    print(
                        f"[측정] SDK 보고 effort={reported} | 사고 블록={answer.thinking_blocks} | "
                        f"출력 토큰={output} | 사고 토큰={thinking}"
                    )
                    if (
                        selected.resolved_model
                        and answer.model != selected.resolved_model
                    ):
                        raise ProbeError(
                            f"응답 모델이 계정에서 해석한 {selected.resolved_model}과 달라요."
                        )
                    if (
                        answer.reported_effort is not None
                        and answer.reported_effort != requested
                    ):
                        raise ProbeError("SDK가 요청과 다른 effort를 보고했어요.")
                if web_case and not report_web(
                    web_case, answer.web_calls, answer.citations
                ):
                    return 1
    except ProbeError as exc:
        print(f"[실패] {exc}", file=sys.stderr)
        return 1
    except (TimeoutError, subprocess.TimeoutExpired):
        print("[실패] 실행 시간이 초과됐어요.", file=sys.stderr)
        return 1
    except ClaudeSDKError as exc:
        print(
            f"[실패] {sdk_error(status=getattr(exc, 'api_error_status', None))}",
            file=sys.stderr,
        )
        return 1
    except OSError as exc:
        print(f"[실패] 로컬 실행 오류 ({type(exc).__name__})", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("[중단] 사용자 취소", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
