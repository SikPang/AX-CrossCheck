# PoC 4.1 · 일반 Chat의 MCP 연결 진단

2026-12-13 기준이에요. **PoC 3과 PoC 4의 일반 Chat 로컬 MCP 직접 호출 판정은 미확인이에요.** 0.2.2의 등록 오류는 0.2.3에서 복구했고, 별도 App Server와 MCP 클라이언트에서 초기화·도구 목록을 확인했어요.

## PoC 3과 현재 설치본 비교

| 차이 | PoC 3 `0.1.0` | PoC 4 `0.2.2` | 수정 `0.2.3` |
| --- | --- | --- | --- |
| 플러그인 ID 및 위치 | `crosscheck-mcp-poc@crosscheck-poc-local`, 같은 이름·마켓플레이스의 `0.1.0/` 캐시 | 같은 ID, `0.2.2/` 캐시 | 같은 ID, `0.2.3/` 캐시 |
| 매니페스트 | 루트 `plugin.json`, `mcp.json`, `requires_local_executor: true` | 같은 포맷, 설명 변경 및 워크플로 스킬 추가 | 버전만 변경 |
| stdio 실행 설정 | `uv`로 `server.py` 실행 | `/bin/sh`로 `launch.sh` 실행. 스크립트가 `uv` 설치 위치를 보완하고 오프라인으로 실행 | 같은 스크립트, 실행 명령은 `sh` |
| 도구와 의존성 | 읽기 전용 `ping`, `echo`. `mcp==2.3.0` | `crosscheck` 및 구독 호출 패키지 추가 | 0.2.2와 동일 |
| 별도 공식 App Server의 등록 결과 | 복원본에서 서버 1개 | 서버 없음 | 서버 1개, 초기화 완료, `ping`·`echo`·`crosscheck` |

Git에는 `30c6b8b`, `3514f5f` 두 커밋이 있고 `poc/` 추적 이력이 없어요. 0.1.0 설치 당시의 경로와 로컬 실행 로그는 당시 작업 기록에서 확인했어요. 0.1.0 캐시가 남아 있지 않아, 당시 파일 생성 패치에서 서버·매니페스트·마켓플레이스를 복원하고 기록에 있는 Ruff 포맷을 재적용했어요. 원본 설치 파일과 바이트 단위로 비교할 수는 없어요. 준비된 `uv` 캐시에서 복원본과 0.2.2 백업본 모두 MCP `2025-11-25` 및 `2026-07-28`로 접속해 `ping`과 한국어 `echo`를 통과했어요.

별도 로컬 폴더 `/private/tmp/crosscheck-poc41-1r5qizwc`에 `restored-poc3`, 현재 설치 변경 전의 `active-0.2.2`, 마켓플레이스·활성 상태·PoC 4 설정의 해당 부분을 백업했어요. 프로필 토큰과 실행 저널은 복사하지 않았어요. 이 경로는 시스템 임시 디렉터리예요.

### PoC 3의 일반 Chat 증거

사용자가 보존된 대화를 다시 확인했어요. 플러그인을 첨부하고 `echo` 호출을 요청한 뒤, 59초 작업과 “명령을 실행했습니다”·“명령 실행됨” 표시를 봤어요. 응답은 입력 문자열과 일치했어요. 명령의 내용·실행 환경과 해당 턴의 MCP 호출 기록은 확인할 수 없었어요. 따라서 일반 Chat의 직접 호출은 **미확인**으로 정정해요. 별도 MCP 클라이언트로 검증한 로컬 `ping`·`echo` 성공은 그대로 기록해요. [PoC 3 관측 기록](MCP.md#검증-기록)

## 실패 위치와 해결

이 Mac의 ChatGPT Desktop은 `26.1209.22210` 빌드 `38863`이에요. 터미널 CLI `0.175.0`과 앱에 포함된 CLI `0.177.1`은 모두 기존 마켓플레이스의 설치·활성 상태를 읽었어요. 0.2.2 설치본의 파일 일곱 개는 현재 소스와 일치했고, 해당 플러그인에 별도 MCP 비활성 설정은 없었어요. 설치·업데이트에는 공식 CLI를 사용했어요.

앱에 포함된 바이너리로 공식 App Server를 별도 시작하고, `plugin/read`와 `mcpServerStatus/list`만 불렀어요. 0.2.2는 설치·활성 상태에서도 `mcpServers=[]`였으며, 지정 서버에 대한 상태 항목도 없었어요. 0.2.2의 복사본에서도 결과가 같았고, 같은 패키지에서 0.1.0의 `uv` 선언을 넣으면 등록됐어요. 복원한 0.1.0에 0.2.2의 `/bin/sh` 선언을 넣자 사라졌어요. `uv`의 절대 경로 역시 등록되지 않았고, 0.2.2에서 명령만 `sh`로 바꾸면 등록됐어요. 공식 호환 포맷으로 만든 로컬 0.1.0 대조본에서도 서버가 보였으므로 포맷 전환은 필요하지 않았어요. [공식 App Server 메서드](https://learn.chatgpt.com/docs/app-server) · [Agent Plugins 규격](https://agent-plugins.org/specification)

Agent Plugins 규격은 `command`에 실행 파일 이름이나 `./`로 시작하는 플러그인 내부 경로를 요구해요. 0.2.2에서 지정한 `/bin/sh`는 규격에 맞지 않아 서버 구성이 등록에서 제외됐어요. 저수준 로컬 MCP SDK는 의도한 절대 경로를 프로세스로 바로 실행할 수 있어서 0.2.2 로컬 테스트만으로는 이 오류가 드러나지 않았어요. **확인한 0.2.2 실패 위치는 서버 프로세스를 띄우기 전의 플러그인 MCP 등록이에요.** 0.2.1 등 앞선 일반 Chat 실패에도 같은 원인이 있었다고 볼 근거는 없어요. [로컬 패키지 예시](https://developers.openai.com/plugins/deploy/desktop-only) · [Agent Plugins 규격](https://agent-plugins.org/specification)

| 점검 단계 | 일반 Chat 0.2.2 | 일반 Chat을 연 Desktop 0.2.3 | 별도 App Server 및 MCP 클라이언트 0.2.3 |
| --- | --- | --- | --- |
| 앱 설치·플러그인 첨부 | 사용자 확인 | 사용자 확인 | 설치·활성 확인 |
| MCP 등록 | 일반 Chat에서는 상태 목록 미노출. 별도 App Server에서 누락 재현 | 해당 세션의 등록 목록은 미관측 | 공식 App Server에서 등록 확인 |
| 프로세스 생성 | 당시 프로세스 기록 미확보 | Desktop이 0.2.3의 `uv` 및 Python 서버를 직접 시작한 것을 확인 | 별도 진단 런타임이 서버를 초기화 |
| 초기화·협상·도구 조회 | 직접 관측 없음 | 해당 일반 Chat 세션의 협상과 조회는 미관측 | 공식 App Server가 초기화 완료 및 도구 3개 보고. 독립 SDK는 두 프로토콜 버전에서 성공 |
| MCP 실행 | Chat에서 `ping` 미노출 | 사용자에게 전달된 응답에서 CrossCheck 실행 도구를 사용할 수 없다고 표시 | 설치본에서 독립 SDK를 통한 `ping → pong` 성공 |

macOS 통합 로그에서 해당 이름으로 필터링한 기간의 시작·협상·도구 조회 기록을 찾지 못했고, 일반 Chat에는 `/mcp` 메뉴가 없었어요. 0.2.3 재시작·첨부 확인 중인 16:28:30~16:28:36 KST에는 설치 경로를 사용하는 프로세스를 관찰했어요. 마지막으로 살아 있던 실행의 부모 관계가 **ChatGPT → Desktop 헬퍼 → 앱 번들 CLI → `uv` → Python**임을 확인했어요. 같은 시간대의 사용자 보고에서는 일반 Chat에 실행 도구가 없었어요. 호스트 프로세스 시작을 확인했지만 해당 스레드에서 이 연결을 사용했는지나 협상 결과까지 확인하지 못했어요. [Desktop 상태 및 피드백 명령](https://learn.chatgpt.com/docs/app/slash-commands) · [OpenAI 지원 진단 안내](https://help.openai.com/en/articles/6614161-how-can-i-contact-support)

추가로 0.1.0용 `mcp`만 준비된 진단 캐시에서는 0.2.2의 오프라인 `uv`가 해석에 필요한 `httpx` 항목이 없어 서버 초기화 전에 종료됐어요. 이 Mac의 기본 캐시에서는 0.2.2와 0.2.3 모두 실행됐어요. GUI의 환경 또는 캐시 차이는 확인할 수 있는 별도 시작 실패 요인이며, 이번 일반 Chat의 원인으로 확인된 것은 아니에요. 기존 사용자 캐시를 삭제하거나 비우지 않았어요. 등록 누락은 여러 복사본에서 명령 표기만 바꿔 재현했으므로, 오래된 메타데이터 캐시만으로 설명되지 않아요. [로컬 업데이트 방식](https://developers.openai.com/plugins/build/plugins#install-a-local-plugin-manually)

## 플러그인 첨부, MCP 호출, Shell 권한

| 항목 | 공식 조건과 현재 환경의 판정 |
| --- | --- |
| 일반 Chat에서 플러그인 첨부 | 설치된 플러그인이 해당 화면·플랜·워크스페이스에 제공될 때 `@`, `+`, 입력창의 Plugins 메뉴 등으로 선택할 수 있어요. 필요한 앱 연결·인증과 사용 권한은 별도예요. 로컬 마켓플레이스의 소스 선택 절차는 Desktop의 Work·Codex에 명시돼요. 현재 Plus의 일반 Chat에서 **CrossCheck 첨부를 관측했어요.** [플러그인 설치·사용](https://help.openai.com/en/articles/20001256-plugins-in-chatgpt) · [로컬 마켓플레이스](https://developers.openai.com/plugins/build/plugins#build-your-own-curated-list) |
| 일반 Chat에서 로컬 MCP 직접 호출 | Desktop 전용 플러그인은 Desktop 앱과 로컬에서 실행되는 스레드가 필요해요. 해당 스레드의 호스트가 서버를 발견하고 도구를 모델에 노출해야 실제 `tools/call`이 가능해요. 개인 Plus의 일반 Chat을 로컬 실행 스레드로 지정하거나 이 stdio MCP를 연결하는 공식 설정은 확인하지 못했어요. 현재 Mac에서는 Desktop의 프로세스 시작을 확인했지만 **일반 Chat의 직접 호출은 미확인**이에요. [Desktop 로컬 MCP](https://developers.openai.com/plugins/deploy/desktop-only) · [MCP 도구 호출 규격](https://modelcontextprotocol.io/specification/latest/server/tools) |
| 일반 Chat에서 Mac Shell 실행 | 일반 Chat의 모델에 Mac Shell을 부여하는 공개 지원 경로는 확인하지 못했어요. 일반 Chat의 데이터 분석용 Python과 Classic의 터미널 화면 읽기는 각각 문서화된 별도 기능이에요. 프로젝트·워크트리의 통합 터미널 문서도 독립 기능을 설명해요. “명령 실행됨” 표시는 명령 내용, 실행 위치, 모드를 입증하지 못해요. [Chat·Work·Codex 구분](https://learn.chatgpt.com/docs/use-chatgpt#choose-how-you-want-to-work) · [데이터 분석](https://help.openai.com/en/articles/8437071-data-analysis-with-chatgpt) · [Classic의 Work with Apps](https://help.openai.com/en/articles/10119604-work-with-apps-on-macos) · [통합 터미널](https://learn.chatgpt.com/docs/integrated-terminal) |
| Work와 Codex의 로컬 권한 | Work는 Desktop에서 해당 계정·워크스페이스에 로컬 실행이 제공되고 사용자가 리소스 접근을 허용하면, 작업 샌드박스와 승인의 범위에서 파일과 Shell을 사용할 수 있어요. Work Cloud의 연결된 컴퓨터 사용은 별도 조건과 정책이 적용돼요. Codex에는 Local·Worktree·Cloud가 명시돼요. 같은 Desktop 앱에서도 Chat·Work·Codex는 다른 실행 화면이고, Work의 로컬 권한을 일반 Chat에 적용하는 설정은 확인하지 못했어요. [Work 실행 모드](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex) · [Work 로컬 보안](https://learn.chatgpt.com/docs/enterprise/chatgpt-work-local-security) · [Codex 실행 환경](https://learn.chatgpt.com/docs/environments/modes) |

별도 클라이언트의 `tools/list`·`tools/call`, Desktop의 서버 시작, 일반 Chat의 플러그인 첨부는 각각 관측 범위가 달라요. 일반 Chat에서 직접 호출했다고 판정하려면 같은 턴의 네이티브 도구 상세나 해당 스레드의 MCP 호출 기록이 필요해요.

## 공식 대체 경로

| 경로 | Plus 개인 계정과 비용 | 로컬 구독 인증 유지 가능성 |
| --- | --- | --- |
| Secure MCP Tunnel | Platform 조직의 터널 ID, 전용 런타임 API Key, RBAC 권한이 필요해요. 별도의 모델 추론 API Key와는 역할이 달라요. 개인 Platform 조직을 사용할 수 있다는 안내는 있지만 Plus 일반 Chat에서 Custom MCP를 등록할 수 있는 권한까지 주지는 않아요. 터널 자체의 별도 이용료는 확인한 공식 가이드에서 찾지 못했어요. | 터널 클라이언트에서 같은 Mac의 stdio/HTTP MCP를 호출할 수 있으므로 B의 구독 자격 증명을 Mac에 둔 구조를 구성할 수 있어요. Chat에 들어오는 MCP 요청·결과는 OpenAI 터널을 경유해요. 이 계정에서는 미검증이에요. [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) · [Custom MCP 계정 조건](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) |
| ChatGPT Sites 기반 플러그인 | Plus에서 Sites를 제공하고 현재 호스팅이 포함돼요. 제작·수정은 Codex 사용량에 포함되고 호스팅에는 별도 자원 한도가 있어요. Site 소유자의 게시와 플러그인 설치·연결이 필요해요. | Site에 호스팅한 MCP는 Mac의 stdio·루프백이나 로컬 인증 프로필에 직접 접근하는 공식 경로가 확인되지 않았어요. 자격 증명을 Mac에 둔 채 이 Python 워커까지 연결하려면 별도의 승인된 통신 구조를 검증해야 해요. [Sites 플러그인 호스팅](https://help.openai.com/en/articles/20001547-hosting-a-plugin-with-chatgpt-sites) · [Plus 호스팅과 사용량](https://help.openai.com/en/articles/20001339-creating-and-using-chatgpt-sites) |
| 일반 Chat의 원격 Custom MCP | 비공개 커스텀 서버 직접 등록은 공식 도움말에 Business·Enterprise·Edu가 명시돼요. 개인 Plus 직접 등록은 지원 범위에 없어요. 공개 플러그인 배포는 심사와 별도의 HTTPS 서버가 필요한 경로이며, 개인용 PoC와 배포 범위가 달라요. 대상 플랜 비용과 서버·중계 비용은 경로에 따라 발생할 수 있어요. | 승인 가능한 플랜에서 MCP 서버나 워커를 Mac에 유지하면 로컬 구독 자격 증명을 그대로 둘 수 있어요. Plus 직접 등록과 현재 로컬 stdio 구성의 원격 노출은 확인되지 않았어요. [Custom MCP 계정 조건](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) · [플러그인 공개 제출](https://developers.openai.com/plugins/deploy/submission) |

## 권장 해결 방법

**개인 Plus에서 실제 일반 Chat과 이 Mac의 구독 워커를 직접 연결하는 자동 경로는 현재 확인되지 않았어요.** 0.2.3의 등록 수정은 유지하고, 로컬 MCP 기반 단일 턴은 보류해요. 공식적으로 요건이 바뀌거나 일반 Chat의 로컬 실행 상태를 확인할 수 있을 때 재검증할 수 있어요.

Plus의 자동화 후보는 Site에 호스팅한 MCP를 일반 Chat에서 쓰는 경로예요. 기존 Mac 워커와의 승인된 연결·인증까지 확인해야 CrossCheck에 적용할 수 있어요. 기존 일반 Chat을 A로 유지해야 한다면, B를 로컬에서 독립 실행하고 답변을 사용자가 A에 전달하는 반자동 흐름은 현재 구성에서 가능해요. 이 흐름의 최종 검증에는 사용자 전달 단계가 들어가요. Plan B의 별도 로컬 UI 범위는 [프로젝트 설계](../AGENTS.md#4-아키텍처-및-대안)에 남겨요. 이번에는 검증 기록만 수정했고 기존 코드, 설치 설정, 모델 사용량에 변화가 없어요.
