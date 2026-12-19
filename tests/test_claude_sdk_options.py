import json
from pathlib import Path
from uuid import uuid4

import pytest

from app.domain.enums import Provider, ReasoningEffort
from app.domain.models import ProviderOptions, VerifiedJobInput
from app.providers.claude_runtime import build_sdk_options


# SDK 옵션 구성에 사용할 합성 Claude 작업 생성.
def make_claude_job(web_search: bool, effort: ReasoningEffort) -> VerifiedJobInput:
    return VerifiedJobInput(
        job_id=uuid4(),
        question="Synthetic question",
        context="",
        options=ProviderOptions(
            provider=Provider.CLAUDE,
            model="claude-sonnet-5-5",
            reasoning_effort=effort,
            web_search=web_search,
        ),
        timeout_seconds=10,
    )


def test_build_sdk_options_disables_tools_when_web_search_is_off(
    tmp_path: Path,
) -> None:
    options = build_sdk_options(
        make_claude_job(False, ReasoningEffort.HIGH),
        tmp_path / "claude",
        tmp_path / "work",
    )

    assert options.tools == []
    assert options.allowed_tools == []
    assert options.disallowed_tools == ["*"]
    assert options.max_turns == 1


def test_build_sdk_options_limits_web_tools_to_the_poc_policy(tmp_path: Path) -> None:
    options = build_sdk_options(
        make_claude_job(True, ReasoningEffort.HIGH),
        tmp_path / "claude",
        tmp_path / "work",
    )

    assert options.tools == ["WebSearch", "WebFetch"]
    assert options.allowed_tools == [
        "WebSearch",
        "WebFetch(domain:www.python.org)",
        "WebFetch(domain:docs.python.org)",
        "WebFetch(domain:peps.python.org)",
    ]
    assert options.disallowed_tools == ["mcp__*"]
    assert options.max_turns == 4


@pytest.mark.parametrize(
    ("web_search", "effort"),
    [(False, ReasoningEffort.LOW), (True, ReasoningEffort.MAX)],
)
def test_build_sdk_options_preserves_request_and_isolation_settings(
    web_search: bool,
    effort: ReasoningEffort,
    tmp_path: Path,
) -> None:
    cli_path = tmp_path / "official cli" / "claude"
    work_dir = tmp_path / "independent job"
    job = make_claude_job(web_search, effort)

    options = build_sdk_options(job, cli_path, work_dir)

    assert options.cli_path == str(cli_path)
    assert options.cwd == str(work_dir)
    assert options.model == "claude-sonnet-5-5"
    assert options.effort == effort.value
    assert options.permission_mode == "dontAsk"
    assert options.mcp_servers == {}
    assert options.strict_mcp_config is True
    assert options.setting_sources == []
    assert options.skills == []
    assert options.extra_args["disable-slash-commands"] is None
    assert options.extra_args["no-session-persistence"] is None
    assert options.extra_args["no-chrome"] is None
    assert options.fallback_model is None
    assert options.session_store is None
    assert options.add_dirs == []
    assert options.continue_conversation is False
    assert options.resume is None
    assert options.session_id is None
    assert options.fork_session is False
    assert isinstance(options.settings, str)
    settings = json.loads(options.settings)
    assert settings["syncClaudeAiSkills"] is False
    assert settings["syncClaudeAiPlugins"] is False
    assert settings["disableAllHooks"] is True
