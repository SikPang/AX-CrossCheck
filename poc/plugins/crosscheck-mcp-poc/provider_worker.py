"""Invoke a subscription provider in a child process with a clean environment."""

import asyncio
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path


def evidence(answer, request: dict, *, effort: str | None, duration: float) -> dict:
    calls = [asdict(call) for call in answer.web_calls]
    sources = {
        source.url: asdict(source)
        for call in answer.web_calls
        for source in (*call.sources, *((call.target,) if call.target else ()))
        if call.status == "completed"
    }
    status = "b_complete"
    if not answer.text.strip():
        status = "incomplete_response"
    elif effort is not None and effort != request["reasoning_effort"]:
        status = "reasoning_effort_mismatch"
    elif request["web_search"] and (
        not any(call["status"] == "completed" for call in calls)
        or any(call["status"] != "completed" for call in calls)
        or not (sources or answer.citations)
    ):
        status = "web_search_failed"
    return {
        "status": status,
        "answer": answer.text,
        "metadata": {
            "model": answer.model,
            "requested_effort": request["reasoning_effort"],
            "reported_effort": effort,
            "web_search": request["web_search"],
            "web_calls": calls,
            "elapsed_seconds": round(duration, 3),
            "output_tokens": answer.output_tokens,
        },
        "sources": list(sources.values()),
        "citations": [asdict(citation) for citation in answer.citations],
    }


def gpt(request: dict) -> dict:
    import httpx
    from siwc_auth import LocalProfile, ProbeError, get_access_token
    from siwc_probe import PROFILE_DIR, model_catalog, request_answer

    start = time.monotonic()
    model, effort = request["model"], request["reasoning_effort"]
    try:
        profile = LocalProfile(PROFILE_DIR)
        with (
            profile.locked(),
            httpx.Client(timeout=httpx.Timeout(12, read=40), trust_env=False) as client,
        ):
            token = get_access_token(client, profile, announce=False)
            catalog = model_catalog(client, token)
            if model not in catalog:
                return {"status": "unsupported_model"}
            if effort not in catalog[model].efforts:
                return {"status": "unsupported_effort"}
            answer = request_answer(
                client,
                token,
                model,
                effort,
                prompt=request["prompt"],
                instructions=request["instructions"],
                web_search=request["web_search"],
            )
        if answer.model != model:
            return {"status": "model_mismatch"}
        return evidence(
            answer, request, effort=answer.effort, duration=time.monotonic() - start
        )
    except httpx.TimeoutException:
        return {"status": "timeout"}
    except httpx.RequestError:
        return {"status": "model_call_failed"}
    except ProbeError as error:
        if error.status in (401, 403) or error.code in {
            "login_required",
            "no_refresh_token_sign_in_again",
            "chatgpt_plan_scope_missing",
            "invalid_grant",
            "invalid_token",
        }:
            return {"status": "authentication_failed"}
        if error.status == 429 or error.code in {
            "rate_limit_exceeded",
            "rate_or_usage_limit",
            "usage_limit_reached",
        }:
            return {"status": "usage_limit"}
        if error.status in (408, 504) or error.code == "stream_deadline_exceeded":
            return {"status": "timeout"}
        if error.status == 402:
            return {"status": "billing_blocked"}
        if error.code in {
            "completed_without_text",
            "stream_ended_without_response_completed",
            "response_incomplete",
            "max_output_tokens",
        }:
            return {"status": "incomplete_response"}
        return {"status": "model_call_failed"}


def claude(request: dict) -> dict:
    from claude_agent_sdk import ClaudeSDKError
    from claude_probe import (
        CONFIG_DIR,
        SDK_EFFORTS,
        ProbeError,
        ask_with_effort,
        auth_status,
        bundled_cli,
        check_local_profile,
        isolated_env,
        one_turn_options,
        sdk_error,
    )

    if request["reasoning_effort"] not in SDK_EFFORTS:
        return {"status": "unsupported_effort"}
    env = isolated_env(os.environ, CONFIG_DIR)
    os.environ.clear()
    os.environ.update(env)
    os.umask(0o077)
    logging.getLogger("claude_agent_sdk").setLevel(logging.CRITICAL + 1)
    start = time.monotonic()
    try:
        check_local_profile()
        cli = bundled_cli()
        with tempfile.TemporaryDirectory(prefix="crosscheck-poc4-claude-") as directory:
            try:
                plan = auth_status(cli, directory)
            except ProbeError:
                return {"status": "authentication_failed"}
            options = one_turn_options(
                cli,
                Path(directory),
                model=request["model"],
                effort=request["reasoning_effort"],
                web=request["web_search"],
            )
            options.system_prompt = f"{options.system_prompt}\n{request['instructions']}"
            answer, model = asyncio.run(
                ask_with_effort(
                    options,
                    55,
                    prompt=request["prompt"],
                    web_search=request["web_search"],
                )
            )
        if answer.model != (model.resolved_model or request["model"]):
            return {"status": "model_mismatch"}
        result = evidence(
            answer,
            request,
            effort=answer.reported_effort,
            duration=time.monotonic() - start,
        )
        result["metadata"].update(
            auth_method="claude.ai", subscription_plan=plan,
            sdk_version=version("claude-agent-sdk"), sdk_duration_ms=answer.sdk_duration_ms,
        )
        return result
    except (TimeoutError, subprocess.TimeoutExpired):
        return {"status": "timeout"}
    except ProbeError as error:
        return {"status": error.code}
    except ClaudeSDKError as error:
        return {
            "status": sdk_error(status=getattr(error, "api_error_status", None)).code
        }


def main() -> None:
    root = Path(sys.argv[1]).resolve(strict=True)
    sys.path.insert(0, str(root))
    request = json.load(sys.stdin)
    provider = request.get("provider") if isinstance(request, dict) else None
    invoke = {"gpt": gpt, "claude": claude}.get(provider) if isinstance(provider, str) else None
    result = invoke(request) if invoke is not None else {"status": "unsupported_provider"}
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
