import os
from pathlib import Path
from types import MappingProxyType

import pytest

from app.providers.claude import build_claude_env

ISOLATION_FLAGS = {
    "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
    "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
    "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    "CLAUDE_CODE_DISABLE_FAST_MODE": "1",
    "CLAUDE_CODE_SAFE_MODE": "1",
    "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
}


def test_build_claude_env_keeps_parent_environment_unchanged(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    original = {"HOME": "/synthetic/home", "ANTHROPIC_API_KEY": "synthetic-key"}
    parent = original.copy()
    monkeypatch.setattr(os, "environ", parent)

    result = build_claude_env(os.environ, tmp_path / "claude-runtime")
    result["HOME"] = "/synthetic/child"

    assert os.environ is parent
    assert parent == original


def test_build_claude_env_copies_only_approved_parent_keys(tmp_path: Path) -> None:
    approved = {
        "HOME": "/synthetic/home",
        "USER": "synthetic-user",
        "LOGNAME": "synthetic-user",
        "PATH": "/synthetic/bin",
        "SHELL": "/bin/sh",
        "TMPDIR": "/synthetic/tmp",
        "TERM": "dumb",
        "LANG": "en_US.UTF-8",
        "LC_ALL": "C",
        "LC_CTYPE": "C",
        "__CF_USER_TEXT_ENCODING": "0:0:0",
    }
    blocked = dict.fromkeys(
        (
            "ANTHROPIC_API_KEY",
            "ANTHROPIC_AUTH_TOKEN",
            "ANTHROPIC_BASE_URL",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "CLAUDE_CODE_USE_BEDROCK",
            "CLAUDE_CODE_USE_VERTEX",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "GOOGLE_APPLICATION_CREDENTIALS",
            "OPENAI_API_KEY",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
            "https_proxy",
            "UNRECOGNIZED_VARIABLE",
        ),
        "synthetic-value",
    )
    config_dir = tmp_path / "claude-runtime"

    result = build_claude_env(MappingProxyType(approved | blocked), config_dir)

    assert result == approved | ISOLATION_FLAGS | {"CLAUDE_CONFIG_DIR": str(config_dir)}


def test_build_claude_env_uses_explicit_config_path_and_fixed_string_flags(
    tmp_path: Path,
) -> None:
    poc_config = tmp_path / "claude-poc"
    runtime_config = tmp_path / "claude runtime" / "profile"
    source = dict.fromkeys(ISOLATION_FLAGS, "synthetic-parent-override")
    source["CLAUDE_CONFIG_DIR"] = str(poc_config)

    result = build_claude_env(source, runtime_config)

    assert result == ISOLATION_FLAGS | {"CLAUDE_CONFIG_DIR": str(runtime_config)}
    assert all(isinstance(value, str) for value in result.values())
    assert not poc_config.exists()
    assert not runtime_config.exists()
