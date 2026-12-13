import asyncio
import json
import unittest
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import AsyncMock, Mock, patch

from claude_agent_sdk import (
    AssistantMessage,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)
from claude_agent_sdk.types import RateLimitEvent, RateLimitInfo, ServerToolUseBlock
from claude_probe import (
    QUESTION,
    Answer,
    ProbeError,
    ask,
    ask_with_effort,
    auth_status,
    collect_answer,
    isolated_env,
    one_turn_options,
)
from reasoning_case import REASONING_QUESTION
from web_cases import RUNNER_URL, WEB_CASES, web_check


def init(**overrides):
    return SystemMessage(
        "init",
        {
            "session_id": "new-session",
            "apiKeySource": "none",
            "tools": [],
            "mcp_servers": [],
            "skills": [],
            "plugins": [],
        }
        | overrides,
    )


def result(**overrides):
    return ResultMessage(
        **(
            {
                "subtype": "success",
                "duration_ms": 500,
                "duration_api_ms": 300,
                "is_error": False,
                "num_turns": 1,
                "session_id": "new-session",
                "terminal_reason": "completed",
            }
            | overrides
        )
    )


async def events(*messages):
    for message in messages:
        yield message


class ConfigurationTests(unittest.TestCase):
    def test_web_configuration_exposes_only_public_web_tools(self):
        options = one_turn_options(Path("/bin/claude"), Path("/scratch"), web=True)
        self.assertEqual(options.tools, ["WebSearch", "WebFetch"])
        self.assertIn("WebFetch(domain:docs.python.org)", options.allowed_tools)
        self.assertNotIn("WebFetch", options.allowed_tools)
        self.assertEqual(options.disallowed_tools, ["mcp__*"])
        self.assertEqual(options.permission_mode, "dontAsk")
        self.assertEqual(options.setting_sources, [])
        self.assertEqual(options.mcp_servers, {})
        self.assertIsNone(options.resume)

    def test_isolated_environment_and_no_tools(self):
        env = isolated_env(
            {
                "HOME": "/test",
                "PATH": "/bin",
                "ANTHROPIC_API_KEY": "mock",
                "CLAUDE_CODE_OAUTH_TOKEN": "mock",
                "ANTHROPIC_BASE_URL": "mock",
                "HTTP_PROXY": "mock",
            },
            Path("/prefs"),
        )
        self.assertEqual(env["HOME"], "/test")
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], "/prefs")
        self.assertEqual(env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"], "1")
        self.assertEqual(env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"], "1")
        self.assertEqual(env["CLAUDE_CODE_SAFE_MODE"], "1")
        self.assertEqual(env["ENABLE_CLAUDEAI_MCP_SERVERS"], "false")
        self.assertFalse(any(value == "mock" for value in env.values()))
        options = one_turn_options(Path("/bin/claude"), Path("/scratch"))
        self.assertEqual(options.setting_sources, [])
        self.assertEqual(options.tools, [])
        self.assertEqual(options.disallowed_tools, ["*"])
        self.assertEqual(options.permission_mode, "dontAsk")
        self.assertEqual(options.mcp_servers, {})
        self.assertIn("disable-slash-commands", options.extra_args)
        self.assertTrue(json.loads(options.settings)["disableAllHooks"])
        self.assertTrue(options.strict_mcp_config)
        self.assertFalse(options.continue_conversation)
        self.assertIsNone(options.resume)

    def test_official_auth_status_accepts_only_personal_subscription(self):
        status = {
            "loggedIn": True,
            "authMethod": "claude.ai",
            "apiProvider": "firstParty",
            "subscriptionType": "pro",
            "email": "test@example.com",
        }
        with patch("claude_probe.subprocess.run") as run:
            run.return_value = CompletedProcess([], 0, stdout=json.dumps(status))
            self.assertEqual(auth_status(Path("claude"), "/scratch"), "pro")
            run.return_value = CompletedProcess(
                [], 0, stdout=json.dumps(status | {"authMethod": "api_key"})
            )
            with self.assertRaisesRegex(ProbeError, "구독 OAuth") as failure:
                auth_status(Path("claude"), "/scratch")
            self.assertNotIn("test@example.com", str(failure.exception))
            run.return_value = CompletedProcess([], 1, stdout='{"loggedIn": false}')
            with self.assertRaisesRegex(ProbeError, "로그인해야"):
                auth_status(Path("claude"), "/scratch")


class MessageTests(unittest.IsolatedAsyncioTestCase):
    async def test_web_search_and_fetch_results_are_correlated_by_id(self):
        model = "claude-sonnet-test"
        citation = f"[Official documentation]({RUNNER_URL})"
        messages = events(
            init(tools=["WebSearch", "WebFetch"]),
            AssistantMessage(
                [
                    ToolUseBlock("search", "WebSearch", {"query": "asyncio.run"}),
                    ToolUseBlock("fetch", "WebFetch", {"url": RUNNER_URL}),
                ],
                model,
            ),
            UserMessage(
                [ToolResultBlock("fetch", "Tool output")],
                tool_use_result={"url": RUNNER_URL, "code": 200, "result": "No."},
            ),
            UserMessage(
                [ToolResultBlock("search", "Tool output")],
                tool_use_result={
                    "results": [{"content": [{"title": "Runner", "url": RUNNER_URL}]}]
                },
            ),
            AssistantMessage([TextBlock(citation)], model),
            result(result=citation),
        )
        with patch("claude_probe.query", return_value=messages) as query:
            options = one_turn_options(Path("claude"), Path("/scratch"), web=True)
            answer = await ask(options, 1, web_case="page")
            query.assert_called_once_with(prompt=WEB_CASES["page"], options=options)
        self.assertTrue(web_check("page", answer.web_calls))
        self.assertFalse(web_check("compare", answer.web_calls))
        self.assertEqual(answer.web_calls[0].sources[0].url, RUNNER_URL)
        self.assertEqual(answer.citations[0].url, RUNNER_URL)

    async def test_web_denials_and_unexpected_tools_fail_closed(self):
        model = "claude-sonnet-test"
        web_init = init(tools=["WebSearch", "WebFetch"])
        fetch = ToolUseBlock("fetch", "WebFetch", {"url": RUNNER_URL})
        messages = events(
            web_init,
            AssistantMessage([fetch], model),
            UserMessage([ToolResultBlock("fetch", "Denied", is_error=True)]),
            AssistantMessage([TextBlock(RUNNER_URL)], model),
            result(),
        )
        answer = await collect_answer(messages, web=True)
        self.assertEqual(answer.web_calls[0].status, "failed")
        self.assertFalse(web_check("page", answer.web_calls))
        with self.assertRaisesRegex(ProbeError, "격리"):
            await collect_answer(
                events(init(tools=["WebSearch", "WebFetch", "Bash"])), web=True
            )
        with self.assertRaisesRegex(ProbeError, "도구 사용"):
            await collect_answer(
                events(
                    web_init,
                    AssistantMessage([ToolUseBlock("bash", "Bash", {})], model),
                ),
                web=True,
            )

    async def test_reasoning_probe_validates_account_then_collects_usage(self):
        model = "claude-sonnet-test"
        options = one_turn_options(Path("/bin/claude"), Path("/scratch"), effort="high")
        with patch("claude_probe.ClaudeSDKClient") as client_type:
            client = client_type.return_value.__aenter__.return_value
            client.get_server_info = AsyncMock(
                return_value={
                    "models": [
                        {
                            "value": "sonnet",
                            "resolvedModel": model,
                            "supportedEffortLevels": ["low", "high"],
                            "supportsAdaptiveThinking": True,
                        }
                    ]
                }
            )
            client.query = AsyncMock()
            client.receive_response = Mock(
                return_value=events(
                    init(effort="high"),
                    AssistantMessage(
                        [
                            ThinkingBlock("mock thinking", "mock signature"),
                            TextBlock("답"),
                        ],
                        model,
                    ),
                    result(
                        model_usage={model: {"outputTokens": 23, "thinkingTokens": 7}}
                    ),
                )
            )
            answer, advertised = await ask_with_effort(options, 1)
            client.query.assert_awaited_once_with(REASONING_QUESTION)
        self.assertEqual(options.effort, "high")
        self.assertEqual(advertised.resolved_model, model)
        self.assertEqual(
            (
                answer.reported_effort,
                answer.thinking_blocks,
                answer.output_tokens,
                answer.thinking_tokens,
            ),
            ("high", 1, 23, 7),
        )

    async def test_unsupported_reasoning_effort_fails_before_sending_prompt(self):
        options = one_turn_options(
            Path("/bin/claude"), Path("/scratch"), effort="xhigh"
        )
        with patch("claude_probe.ClaudeSDKClient") as client_type:
            client = client_type.return_value.__aenter__.return_value
            client.get_server_info = AsyncMock(
                return_value={
                    "models": [
                        {
                            "value": "sonnet",
                            "resolvedModel": "claude-sonnet-test",
                            "supportedEffortLevels": ["low"],
                        }
                    ]
                }
            )
            client.query = AsyncMock()
            with self.assertRaisesRegex(ProbeError, "지원하지"):
                await ask_with_effort(options, 1)
            client.query.assert_not_awaited()

    async def test_collects_text_only_after_success(self):
        messages = events(
            init(plugins=[{"name": "test-metadata", "path": ""}]),
            AssistantMessage([TextBlock("테스트 응답")], "claude-sonnet-test"),
            result(),
        )
        self.assertEqual(
            await collect_answer(messages),
            Answer("테스트 응답", "claude-sonnet-test", 500, plugin_entries=1),
        )

    async def test_fails_closed_for_tool_or_api_key_at_start(self):
        settings = (
            ({"tools": ["Bash"]}, "격리"),
            ({"mcp_servers": [{"name": "test-server"}]}, "격리"),
            ({"skills": ["test-skill"]}, "격리"),
            ({"apiKeySource": "ANTHROPIC_API_KEY"}, "API 키"),
        )
        for override, expected in settings:
            with (
                self.subTest(override=override),
                self.assertRaisesRegex(ProbeError, expected),
            ):
                await collect_answer(events(init(**override)))
        tools = (
            ToolUseBlock(id="tool-one", name="Bash", input={}),
            ServerToolUseBlock(id="tool-two", name="web_search", input={}),
        )
        for tool in tools:
            with (
                self.subTest(tool=tool.name),
                self.assertRaisesRegex(ProbeError, "도구 사용"),
            ):
                await collect_answer(
                    events(init(), AssistantMessage([tool], "claude-sonnet-test"))
                )

    async def test_auth_and_rate_limit_use_structured_errors(self):
        with self.assertRaisesRegex(ProbeError, "인증 또는 권한"):
            await collect_answer(events(result(is_error=True, api_error_status=401)))
        limit = RateLimitEvent(
            rate_limit_info=RateLimitInfo(status="rejected"),
            uuid="event-one",
            session_id="new-session",
        )
        with self.assertRaisesRegex(ProbeError, "사용량 또는 요청 한도"):
            await collect_answer(events(init(), limit))
        with self.assertRaisesRegex(ProbeError, "사용량 또는 요청 한도"):
            await collect_answer(events(result(is_error=True, api_error_status=429)))

    async def test_eof_and_other_session_cannot_count_as_success(self):
        text = AssistantMessage([TextBlock("partial")], "claude-sonnet-test")
        with self.assertRaisesRegex(ProbeError, "ResultMessage"):
            await collect_answer(events(init(), text))
        with self.assertRaisesRegex(ProbeError, "일치하지"):
            await collect_answer(
                events(init(), text, result(session_id="previous-session"))
            )

    async def test_timeout_closes_query_with_the_exact_question(self):
        closed = asyncio.Event()

        async def stalled():
            try:
                yield init()
                await asyncio.Event().wait()
            finally:
                closed.set()

        options = one_turn_options(Path("/bin/claude"), Path("/scratch"))
        with patch("claude_probe.query", return_value=stalled()) as mock:
            with self.assertRaises(TimeoutError):
                await ask(options, 0.02)
            mock.assert_called_once_with(prompt=QUESTION, options=options)
        self.assertTrue(closed.is_set())
