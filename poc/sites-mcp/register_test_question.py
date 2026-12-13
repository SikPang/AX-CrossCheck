"""Register the non-sensitive PoC 4.3 question as the Site owner."""

import argparse
import getpass
import json
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from local_worker import HTTP_TIMEOUT, SITE, BlockRedirects

QUESTION = "합이 17이고 곱이 60인 두 양의 정수를 구하고, 순서를 무시하면 해가 하나뿐인 이유를 설명해 줘."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--credentials-json", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not sys.stdin.isatty():
        print("registration_error: terminal_required", file=sys.stderr)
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
        data=json.dumps({"question": QUESTION}, ensure_ascii=False).encode("utf-8"),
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
            if response.status != 201 or result.get("status") != "registered":
                raise ValueError
            print(json.dumps({key: result[key] for key in ("test_question_id", "expires_at")}))
    except HTTPError as exc:
        print(f"registration_error: http_{exc.code}", file=sys.stderr)
        exc.close()
        return 1
    except (URLError, OSError, ValueError, AttributeError, KeyError, UnicodeError):
        print("registration_error: request_failed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
