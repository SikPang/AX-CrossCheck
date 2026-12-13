"""Register a non-sensitive question and prepare a message for normal ChatGPT Chat."""

import argparse
import getpass
import json
import re
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from local_worker import (
    HTTP_TIMEOUT,
    PROVIDER_MODELS,
    REASONING_EFFORTS,
    SITE,
    BlockRedirects,
    valid_uuid,
)


def read_question(path):
    if path is not None:
        return path.read_bytes().decode("utf-8")
    print("비민감 테스트 질문을 입력하세요. 마지막 줄에 /done을 입력하면 등록해요.", file=sys.stderr)
    lines = []
    for line in sys.stdin:
        text = line.removesuffix("\n")
        if text == "/done":
            break
        lines.append(text)
    return "\n".join(lines)


def chat_message(question, test_question_id, options, mode):
    payload = json.dumps({
        "test_question_id": test_question_id, "question": question, **options,
    }, ensure_ascii=False, indent=2)
    # JSON keeps whitespace and line breaks unambiguous. Use a longer Markdown
    # fence if the question itself contains a run of backticks.
    backticks = max((len(part) for part in re.findall(r"`+", payload)), default=0)
    fence = "`" * max(3, backticks + 1)
    block = f"{fence}json\n{payload}\n{fence}"
    if mode == "project":
        return block
    return (
        "아래 JSON의 question을 질문 원문으로 사용해 줘. JSON 문자열을 디코딩한 줄바꿈과 공백을 그대로 유지해 줘.\n"
        "먼저 스스로 풀어 최초 답변을 작성한 뒤 CrossCheck Sites MCP PoC의 crosscheck 도구를 직접 한 번 호출해 줘.\n"
        "test_question_id, question, provider, model, reasoning_effort, web_search는 아래 값 그대로 쓰고 "
        "context는 빈 문자열, initial_answer는 네 최초 답변으로 지정해 줘.\n"
        "같은 턴에 B의 주장과 공식 근거를 검증해 최초 답변, B 답변, 최종 답변을 구분해 줘. "
        "status, job_id, execution_id와 B의 web_evidence 검색·원문 조회 여부를 알려 줘. "
        "A가 직접 확인한 출처는 실제 URL로 보여 주고, 확인하지 못한 주장은 미확인으로 표시해 줘. "
        "도구가 실패하면 실패 상태를 밝히고 A 답변만 교차 검증 미완료로 표시해 줘. "
        "Shell이나 별도 HTTP 요청은 사용하지 마.\n\n" + block
    )


def copy_to_clipboard(message):
    if sys.platform != "darwin":
        return False
    try:
        subprocess.run(["/usr/bin/pbcopy"], input=message.encode("utf-8"), check=True,
                       timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, UnicodeError, subprocess.SubprocessError):
        return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question-file", type=Path, help="Read the exact UTF-8 question from this file")
    parser.add_argument("--mode", choices=("explicit", "project"), default="explicit",
                        help="Generate explicit tool instructions or just the project JSON payload")
    parser.add_argument("--provider", choices=PROVIDER_MODELS, default="gpt")
    parser.add_argument("--model", help="Verified model ID for the selected provider")
    parser.add_argument("--reasoning-effort", choices=REASONING_EFFORTS, default="medium")
    parser.add_argument("--web-search", action="store_true", help="Authorize web search for this registration")
    parser.add_argument("--copy", action="store_true", help="Also copy the message to the macOS clipboard")
    parser.add_argument("--credentials-json", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    model = PROVIDER_MODELS[args.provider] if args.model is None else args.model
    if model != PROVIDER_MODELS[args.provider]:
        parser.error(f"{args.provider} supports --model {PROVIDER_MODELS[args.provider]} in this PoC")
    options = {"provider": args.provider, "model": model, "reasoning_effort": args.reasoning_effort,
               "web_search": args.web_search}
    if not sys.stdin.isatty():
        print("registration_error: terminal_required", file=sys.stderr)
        return 1
    try:
        question = read_question(args.question_file)
        if not question.strip() or len(question.encode("utf-8")) > 8192:
            raise ValueError
    except (OSError, UnicodeError, ValueError):
        print("registration_error: invalid_question", file=sys.stderr)
        return 1
    try:
        if args.credentials_json:
            values = json.loads(getpass.getpass("Sites/등록 자격 증명 JSON (숨김)> "))
            site_token, registration_token = values["sites_token"], values["registration_token"]
        else:
            site_token = getpass.getpass("Sites 서비스 토큰 (숨김)> ")
            registration_token = getpass.getpass("테스트 질문 등록 토큰 (숨김)> ")
        if not (
            isinstance(site_token, str) and re.fullmatch(r"[!-~]{1,4096}", site_token)
            and isinstance(registration_token, str) and re.fullmatch(r"[0-9a-f]{64}", registration_token)
        ):
            raise ValueError
    except (ValueError, TypeError, KeyError, EOFError):
        print("registration_error: invalid_credentials", file=sys.stderr)
        return 1
    request = Request(
        SITE + "/owner/test-questions",
        data=json.dumps({"question": question, **options}, ensure_ascii=False).encode("utf-8"),
        headers={
            "OAI-Sites-Authorization": f"Bearer {site_token}",
            "X-CrossCheck-Registration-Token": registration_token,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with build_opener(ProxyHandler({}), BlockRedirects()).open(request, timeout=HTTP_TIMEOUT) as response:
            result = json.loads(response.read(4096))
            if (response.status != 201 or result.get("status") != "registered"
                    or not valid_uuid(result.get("test_question_id"))):
                raise ValueError
            registration = {key: result[key] for key in ("test_question_id", "expires_at")}
    except HTTPError as exc:
        print(f"registration_error: http_{exc.code}", file=sys.stderr)
        exc.close()
        return 1
    except (URLError, OSError, ValueError, AttributeError, KeyError, UnicodeError):
        print("registration_error: request_failed", file=sys.stderr)
        return 1
    message = chat_message(question, registration["test_question_id"], options, args.mode)
    print(json.dumps(registration), file=sys.stderr)
    if args.copy and not copy_to_clipboard(message):
        print("clipboard_error: 아래 메시지를 직접 복사하세요.", file=sys.stderr)
    print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
