import os
import stat
from pathlib import Path


def default_claude_config_dir() -> Path:
    return Path.home() / ".config" / "crosscheck-ai" / "claude"


def validate_claude_profile(config_dir: Path) -> None:
    info = config_dir.lstat()
    resolved = config_dir.resolve(strict=True)
    home = Path.home()
    separate_from = (
        default_claude_config_dir().with_name("claude-poc"),
        home / ".claude",
    )
    for other in separate_from:
        other = other.resolve()
        if any(
            str(path).casefold() == str(other).casefold()
            for path in (resolved, *resolved.parents)
        ):
            raise ValueError("Claude requires a separate CrossCheck profile")

    if (
        not config_dir.is_absolute()
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise ValueError("Claude requires an owner-only profile directory")


def is_personal_subscription(status: object, config_dir: Path) -> bool:
    if not isinstance(status, dict):
        return False
    # Older bundled CLIs do not include configDirectory.
    reported_dir = status.get("configDirectory", str(config_dir))
    return (
        status.get("loggedIn") is True
        and status.get("authMethod") == "claude.ai"
        and status.get("apiProvider") == "firstParty"
        and status.get("subscriptionType") in ("pro", "max", "ultra")
        and isinstance(reported_dir, str)
        and Path(reported_dir).is_absolute()
        and Path(reported_dir).resolve() == config_dir.resolve()
    )
