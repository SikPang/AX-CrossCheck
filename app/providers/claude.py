import os
from collections.abc import Mapping
from pathlib import Path

# llowlist(허용 목록) 방식을 사용
# 현재 환경 변수를 모두 복사하고 위험한 항목을 삭제하는 Denylist 방식보다, 필요한 환경 변수만 선택해서 전달하는 방식이 인증 관련 변수의 의도하지 않은 상속을 방지하기 좋음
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

def build_claude_env(source: Mapping[str, str], config_dir: Path) -> dict[str, str]:
    env = {
        key: source[key]
        for key in _BASE_ENV
        if key in source
    }

    env.update({
        "CLAUDE_CONFIG_DIR": str(config_dir),
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_SKIP_PROMPT_HISTORY": "1",
        "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_SAFE_MODE": "1",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    })

    return env