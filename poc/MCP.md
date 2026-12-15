# PoC 3 · 일반 Chat의 MCP 연결 검증

이 검증의 시작점과 종료점은 일반 Chat이에요. CrossCheck 설계에서 Agent A는 현재 Chat에서 직접 초안을 만들고 최종 검증해요. Agent B는 이후 별도 Research & Reasoning Agent가 맡으며, 이 PoC에서는 `ping`과 `echo`만 실행해요. 한 턴에서 A의 초안이 먼저 만들어지는지는 PoC 4에서 시험해요.

## 프로토콜과 연결 구조

- **Host**는 도구를 보여 주고 호출을 결정하는 ChatGPT예요. Host 쪽 **Client**가 서버와 JSON-RPC 2.0 메시지를 교환해요. **Server**는 도구 스키마와 실행 결과를 돌려줘요.
- 협상형 버전 `2025-11-25`는 `initialize`와 `notifications/initialized`로 버전과 기능을 확인해요. `2026-07-28`은 `server/discover`와 요청별 메타데이터를 사용해요. 두 버전 모두 `tools/list`로 입력 스키마를 조회하고 `tools/call`로 이름과 인자를 전달해요. `ping()`은 애플리케이션 도구이며 MCP의 연결 확인용 `ping` 메서드와 이름만 같아요. [버전 및 호환성](https://modelcontextprotocol.io/specification/latest/basic/versioning) · [도구 규격](https://modelcontextprotocol.io/specification/latest/server/tools)
- **stdio**에서는 Desktop 같은 로컬 Host가 Python 프로세스를 띄워 stdin/stdout으로 통신해요. **Streamable HTTP**에서는 Client가 `/mcp`에 HTTP 요청을 보내고 JSON 또는 SSE 응답을 받아요. 이번 HTTP 서버는 `127.0.0.1`에서만 열어요. [전송 규격](https://modelcontextprotocol.io/specification/latest/basic/transports)

## 로컬 재현

저장소 루트에서 Python 3.12와 `uv`로 실행해요. 서버와 검사 도구 모두 공식 `mcp==2.3.0`을 사용해요.

```sh
# stdio는 검사 도구가 서버를 직접 시작해요.
uv run --script poc/mcp_probe.py

# HTTP는 첫 번째 터미널에서 서버를 시작해요.
uv run --script poc/plugins/crosscheck-mcp-poc/server.py --transport streamable-http

# 두 번째 터미널에서 실행해요.
uv run --script poc/mcp_probe.py --http-port 8765
```

`server.py`가 읽기 전용 `ping()`과 `echo(message: str)`를 등록해요. `mcp_probe.py`는 각각의 전송으로 `legacy`와 `auto`를 실행하고, 협상된 버전과 도구 목록·스키마·응답을 검사해요. 한글·줄바꿈·따옴표를 포함한 문자열과 빈 문자열이 그대로 반환되고, 필수 인자가 없으면 `echo`가 오류를 반환해야 해요.

## 일반 Chat 연결 경로

| 경로 | 조건 |
| --- | --- |
| Desktop 로컬 플러그인 | 공식 문서상 Desktop 전용 플러그인은 로컬에서 실행되는 스레드에서 쓸 수 있어요. 로컬 마켓플레이스의 설치 흐름은 Work/Codex에서 문서화돼 있으므로, 설치 여부와 일반 Chat에서의 실제 노출·호출을 확인해야 해요. [Desktop 전용 플러그인](https://developers.openai.com/plugins/deploy/desktop-only) · [로컬 마켓플레이스](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually) |
| ChatGPT Sites | Sites는 Plus·Pro와 해당 Business·Enterprise 워크스페이스에서 제공돼요. Site 소유자의 게시, 플러그인 설치·연결, 사용자의 Site 접근이 필요해요. 호스팅된 MCP에서 이번 Mac의 `127.0.0.1`이나 로컬 구독 프로필에 직접 접근하는 공식 경로는 확인하지 못했어요. [Sites 플랜 조건](https://help.openai.com/en/articles/20001339-creating-and-using-chatgpt-sites) · [Sites 플러그인 연결](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites) |
| 원격 Custom MCP | ChatGPT 웹의 직접 연결은 공식 도움말이 Business·Enterprise·Edu의 계정과 권한을 명시해요. 연결에는 공개 HTTPS MCP 주소 또는 권한을 갖춘 Secure MCP Tunnel이 필요해요. 개인 Plus의 직접 등록과 사용은 확인하지 못했어요. [Custom MCP](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) · [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) |

### 당시 Desktop 확인 절차

1. 이 Mac에는 공식 CLI로 `crosscheck-poc-local` 목록을 등록했어요. 다른 환경에서 재현할 때는 저장소 루트에서 `codex plugin marketplace add ./poc`로 등록해요. 이 명령은 Desktop에 표시할 로컬 플러그인 목록을 등록해요.
2. Mac용 ChatGPT 앱의 **Plugins**에서 `crosscheck-poc-local` 소스를 찾아 **CrossCheck MCP PoC**를 설치해요. 소스가 표시되지 않으면 공식 CLI `codex plugin add crosscheck-mcp-poc@crosscheck-poc-local`로 로컬 설치를 완료할 수 있어요. 이 Mac에서는 CLI 설치와 활성 상태까지 확인했어요.
3. 새 **Chat**을 열고 입력창에서 `@CrossCheck MCP PoC`를 선택해요. `ping을 실제로 호출한 뒤 echo에 crosscheck-poc3-chat-01을 전달하고 두 도구의 실행 결과를 보여 줘`를 보내요.
4. 도구 호출 상세에서 `ping` → `pong`, `echo` → `crosscheck-poc3-chat-01`을 확인해요. 말풍선의 문자열만으로는 도구가 실행됐는지 판정할 수 없어요. [도구 사용 및 결과 확인](https://developers.openai.com/api/docs/guides/custom-mcp-server#how-to-use)

## 검증 기록

- 로컬 stdio와 Streamable HTTP에서 `2025-11-25`, `2026-07-28` 두 버전 모두 통과했어요.
- 로컬 마켓플레이스 등록과 CLI 설치·활성을 확인했어요. 별도 로컬 MCP 클라이언트에서 설치본의 `mcp.json`으로 프로세스를 띄워 도구 조회, `ping`, `echo` 실행을 확인했어요.
- **일반 Chat MCP 직접 호출 판정은 미확인이에요.** 당시 대화를 다시 확인했을 때 플러그인 첨부와 `echo` 직접 호출 요청이 있었어요. 59초 작업 후 “명령을 실행했습니다”와 “명령 실행됨”이 표시됐고, 최종 답변에는 입력과 일치하는 `CrossCheck PoC 3 — 한글 테스트 42`가 들어 있었어요. 명령 실행 상세와 해당 턴의 MCP 호출 기록을 확인할 수 없어 직접 호출과 Shell을 통한 간접 실행을 구분할 수 없어요. 별도 직접 호출 증거 없이 당시 `ping`의 성공도 확정하지 않아요.
- PoC 4에서는 0.2.3 설치본이 로컬 검사와 Desktop의 서버 시작을 통과했어요. 일반 Chat 응답에서는 플러그인 도구를 사용할 수 없다고 표시됐어요. [실행 환경과 공식 지원 범위](CONNECTION.md)
