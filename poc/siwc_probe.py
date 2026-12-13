# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["httpx>=0.28,<1", "PyJWT[crypto]>=2.10.1,<3"]
# ///
"""PoC 1 CLI for the public Responses API with a ChatGPT OAuth token."""

import argparse
import json
import re
import sys
import time
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import httpx
from reasoning_case import REASONING_QUESTION
from siwc_auth import (
    PLAN_SCOPE,
    RESOURCE,
    LocalProfile,
    ProbeError,
    api_json,
    error_code,
    get_access_token,
    sign_in,
    sign_out,
)
from web_cases import (
    WEB_CASES,
    WEB_INSTRUCTIONS,
    Source,
    WebCall,
    report_web,
    source,
)

PROFILE_DIR = Path.home() / ".config" / "crosscheck-ai" / "siwc-poc"
QUESTION = "Python의 asyncio가 무엇인지 한 문장으로 설명해 줘."
RESPONSES_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


@dataclass(frozen=True)
class PlanModel:
    name: str
    efforts: tuple[str, ...]
    default_effort: str | None


@dataclass(frozen=True)
class Answer:
    text: str
    model: str | None
    effort: str | None
    output_tokens: int | None
    reasoning_tokens: int | None
    web_calls: tuple[WebCall, ...] = ()
    citations: tuple[Source, ...] = ()
    web_events: tuple[str, ...] = ()


def model_catalog(client: httpx.Client, token: str) -> dict[str, PlanModel]:
    response = client.get(
        f"{RESOURCE}/models", headers={"Authorization": f"Bearer {token}"}
    )
    models = api_json(response, "모델 목록").get("models")
    if not isinstance(models, list):
        raise ProbeError("모델 목록", "invalid_model_catalog")
    visible = {}
    for model in models:
        if isinstance(model, dict) and model.get("visibility") == "list":
            slug = model.get("slug")
            if isinstance(slug, str) and slug:
                name = model.get("display_name")
                levels = model.get("supported_reasoning_levels")
                efforts = (
                    tuple(
                        level["effort"]
                        for level in levels
                        if isinstance(level, dict)
                        and level.get("effort") in RESPONSES_EFFORTS
                    )
                    if isinstance(levels, list)
                    else ()
                )
                default = model.get("default_reasoning_level")
                visible[slug] = PlanModel(
                    name if isinstance(name, str) else slug,
                    efforts,
                    default if default in RESPONSES_EFFORTS else None,
                )
    if not visible:
        raise ProbeError("모델 목록", "no_visible_models")
    return visible


def list_models(client: httpx.Client, token: str) -> dict[str, str]:
    return {slug: model.name for slug, model in model_catalog(client, token).items()}


def require_effort(model: str, info: PlanModel, effort: str) -> None:
    if effort not in info.efforts or effort not in RESPONSES_EFFORTS:
        levels = ", ".join(info.efforts) or "미보고"
        raise ProbeError(
            "모델 목록", f"unsupported_reasoning_effort ({model}: {levels})"
        )


def sse_events(lines: Iterable[str]) -> Iterator[dict]:
    """An SSE event is dispatched at its empty line, possibly with several data lines."""
    data: list[str] = []
    deadline = time.monotonic() + 180
    for line in lines:
        if time.monotonic() > deadline:
            raise ProbeError("응답", "stream_deadline_exceeded")
        if line.startswith("data:"):
            data.append(line[5:].removeprefix(" "))
        if not line and data:
            payload = "\n".join(data)
            data.clear()
            if payload == "[DONE]":
                return
            try:
                event = json.loads(payload)
            except ValueError:
                raise ProbeError("응답", "invalid_sse_json") from None
            if not isinstance(event, dict):
                raise ProbeError("응답", "invalid_sse_event")
            yield event


def read_web_item(
    item: dict, calls: dict[str, WebCall], citations: dict[str, Source]
) -> None:
    if item.get("type") == "web_search_call" and isinstance(item.get("id"), str):
        call_id = item["id"]
        previous = calls.get(call_id, WebCall("미보고", "미보고"))
        action = item.get("action")
        action = action if isinstance(action, dict) else {}
        sources = tuple(
            parsed
            for row in action.get("sources") or []
            if isinstance(row, dict)
            and (parsed := source(row.get("url"), row.get("title"))) is not None
        )
        calls[call_id] = WebCall(
            action.get("type") or previous.action,
            item.get("status") or previous.status,
            sources or previous.sources,
            source(action.get("url")) or previous.target,
        )
    if item.get("type") == "message":
        for content in item.get("content") or []:
            if not isinstance(content, dict) or content.get("type") != "output_text":
                continue
            for entry in content.get("annotations") or []:
                if isinstance(entry, dict) and entry.get("type") == "url_citation":
                    citation = source(entry.get("url"), entry.get("title"))
                    if citation:
                        citations[citation.url] = citation


def read_answer(events: Iterable[dict]) -> Answer:
    text_parts: dict[tuple[int, int], list[str]] = {}
    calls: dict[str, WebCall] = {}
    citations: dict[str, Source] = {}
    web_events: dict[str, None] = {}
    for event in events:
        kind = event.get("type")
        if kind in (
            "response.web_search_call.in_progress",
            "response.web_search_call.searching",
            "response.web_search_call.completed",
        ):
            call_id = event.get("item_id")
            if isinstance(call_id, str):
                previous = calls.get(call_id, WebCall("미보고", "미보고"))
                calls[call_id] = WebCall(
                    previous.action,
                    kind.rsplit(".", 1)[-1],
                    previous.sources,
                    previous.target,
                )
                web_events[kind] = None
        elif kind == "response.output_item.done" and isinstance(
            event.get("item"), dict
        ):
            read_web_item(event["item"], calls, citations)
        elif kind == "response.output_text.delta":
            output = event.get("output_index", 0)
            content = event.get("content_index", 0)
            if not isinstance(event.get("delta"), str) or any(
                type(index) is not int or index < 0 for index in (output, content)
            ):
                raise ProbeError("응답", "invalid_text_delta")
            text_parts.setdefault((output, content), []).append(event["delta"])
        elif kind == "response.completed":
            text = "\n".join(
                "".join(text_parts[key]) for key in sorted(text_parts)
            ).strip()
            if not text:
                raise ProbeError("응답", "completed_without_text")
            response = event.get("response") or {}
            for item in response.get("output") or []:
                if isinstance(item, dict):
                    read_web_item(item, calls, citations)
            reasoning = response.get("reasoning") or {}
            usage = response.get("usage") or {}
            token_details = usage.get("output_tokens_details") or {}
            return Answer(
                text,
                response.get("model"),
                reasoning.get("effort"),
                usage.get("output_tokens"),
                token_details.get("reasoning_tokens"),
                tuple(calls.values()),
                tuple(citations.values()),
                tuple(web_events),
            )
        elif kind in ("response.failed", "response.incomplete", "error"):
            response = event.get("response")
            response = response if isinstance(response, dict) else {}
            error = response.get("error") or event.get("error") or event
            error = error if isinstance(error, dict) else {}
            incomplete = response.get("incomplete_details")
            reason = incomplete.get("reason") if isinstance(incomplete, dict) else None
            raise ProbeError(
                "응답", error_code(error.get("code") or reason, kind.replace(".", "_"))
            )
    raise ProbeError("응답", "stream_ended_without_response_completed")


def collect_response(events: Iterable[dict]) -> str:
    return read_answer(events).text


def request_answer(
    client: httpx.Client,
    token: str,
    model: str,
    effort: str | None = None,
    *,
    web_case: str | None = None,
    prompt: str | None = None,
    instructions: str | None = None,
    web_search: bool = False,
) -> Answer:
    question = (
        prompt
        if prompt is not None
        else (
            WEB_CASES[web_case]
            if web_case
            else (REASONING_QUESTION if effort is not None else QUESTION)
        )
    )
    payload = {
        "model": model,
        "input": [{"role": "user", "content": question}],
        "stream": True,
        "store": False,
    }
    if effort is not None:
        payload["reasoning"] = {"effort": effort}
    if instructions is not None:
        payload["instructions"] = instructions
    if web_case is not None or web_search:
        payload.update(
            tools=[{"type": "web_search"}],
            include=["web_search_call.action.sources"],
        )
        payload.setdefault("instructions", WEB_INSTRUCTIONS)
    with client.stream(
        "POST",
        f"{RESOURCE}/responses",
        headers={"Authorization": f"Bearer {token}"},
        json=payload,
    ) as response:
        if not response.is_success:
            response.read()
            api_json(response, "모델 호출")
        media_type = (
            response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        )
        response.encoding = "utf-8"
        try:
            return read_answer(sse_events(response.iter_lines()))
        except ProbeError as exc:
            if (
                exc.code != "stream_ended_without_response_completed"
                or media_type == "text/event-stream"
            ):
                raise
            if not re.fullmatch(r"[a-z0-9_.+-]{1,60}/[a-z0-9_.+-]{1,60}", media_type):
                media_type = "unknown"
            raise ProbeError(
                "모델 호출",
                f"expected_sse_response (content-type={media_type})",
                response.status_code,
                response.headers.get("x-request-id", ""),
            ) from None


def ask(client: httpx.Client, token: str, model: str) -> str:
    return request_answer(client, token, model).text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    login = commands.add_parser("login", help="공식 브라우저 로그인 및 구독 권한 확인")
    login.add_argument(
        "--reconsent", action="store_true", help="기존 연결에 구독 동의를 다시 요청"
    )
    commands.add_parser("models", help="로그인 계정에 제공되는 모델 목록 조회")
    run = commands.add_parser("run", help="고정 질문을 한 번 전송")
    run.add_argument(
        "--model", help="모델 slug. 생략하면 계정 목록의 첫 번째 표시 모델을 사용해요."
    )
    run.add_argument(
        "--effort",
        choices=RESPONSES_EFFORTS,
        help="Responses reasoning.effort를 설정하고 PoC 2.1의 공통 문제를 전송",
    )
    run.add_argument(
        "--plan-credits-disabled",
        action="store_true",
        help="계정에서 포함 사용량 소진 후 앱의 크레딧 사용이 꺼졌음을 확인",
    )
    run.add_argument("--web", action="store_true", help="내장 web_search 승인")
    run.add_argument("--web-case", choices=WEB_CASES, help="공개 웹 검증 질문 선택")
    commands.add_parser("logout", help="갱신 세션 폐기 및 로컬 토큰 정리")
    args = parser.parse_args()
    if args.command == "run" and args.web_case and not args.web:
        parser.error("--web-case는 --web과 함께 지정하세요.")
    if args.command == "run" and not args.plan_credits_disabled:
        parser.error(
            "ChatGPT 설정 → 사용량에서 앱의 크레딧 사용이 꺼졌는지 확인한 뒤 "
            "--plan-credits-disabled를 지정하세요."
        )
    try:
        profile = LocalProfile(PROFILE_DIR)
        with (
            profile.locked(),
            httpx.Client(
                timeout=httpx.Timeout(30, read=90),
                trust_env=False,
                follow_redirects=False,
            ) as client,
        ):
            if args.command == "login":
                tokens = sign_in(client, profile, reconsent=args.reconsent)
                if PLAN_SCOPE not in tokens["scopes"]:
                    raise ProbeError("동의", "chatgpt_plan_scope_missing")
                print(f"[동의] {PLAN_SCOPE} 확인", flush=True)
                return 0
            if args.command == "logout":
                sign_out(client, profile)
                return 0
            token = get_access_token(client, profile)
            models = model_catalog(client, token)
            print(f"[모델 목록] 표시 모델 {len(models)}개", flush=True)
            if args.command == "models":
                for slug, model_info in models.items():
                    levels = ", ".join(model_info.efforts) or "미보고"
                    print(
                        f"{slug} — {model_info.name} | effort: {levels} | "
                        f"카탈로그 기본값: {model_info.default_effort or '미보고'}"
                    )
                return 0
            model = args.model or next(iter(models))
            if model not in models:
                raise ProbeError("모델 목록", "requested_model_not_in_catalog")
            effort = args.effort
            if effort is not None:
                require_effort(model, models[model], effort)
            print(
                f"[모델 호출] {model} | reasoning.effort={effort or '생략'}", flush=True
            )
            start = time.perf_counter()
            web_case = (args.web_case or "latest") if args.web else None
            try:
                answer = request_answer(client, token, model, effort, web_case=web_case)
            except (ProbeError, httpx.RequestError):
                if web_case:
                    print(f"[웹 검증 중단] 경과 {time.perf_counter() - start:.2f}초")
                raise
            elapsed = time.perf_counter() - start
            print(f"[응답] response.completed\n{answer.text}")
            reported = answer.effort if answer.effort is not None else "미보고"
            print(
                f"[측정] 모델={answer.model or '미보고'} | 응답 effort={reported} | "
                f"출력 토큰={answer.output_tokens if answer.output_tokens is not None else '미보고'} | "
                f"추론 토큰={answer.reasoning_tokens if answer.reasoning_tokens is not None else '미보고'} | "
                f"경과={elapsed:.2f}초"
            )
            if (
                effort is not None
                and answer.effort is not None
                and answer.effort != effort
            ):
                raise ProbeError("응답", "reasoning_effort_mismatch")
            print(
                "[사용량] 구독 OAuth 호출 완료. 계정 설정에서 사용량 반영을 확인하세요."
            )
            if web_case:
                print(f"[웹 SSE] {', '.join(answer.web_events) or '없음'}")
                if not report_web(web_case, answer.web_calls, answer.citations):
                    return 1
    except ProbeError as exc:
        print(exc, file=sys.stderr)
        return 1
    except httpx.RequestError as exc:
        print(f"[네트워크] {type(exc).__name__}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"[로컬 환경] {type(exc).__name__} | errno={exc.errno}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("[중단] 사용자 취소", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
