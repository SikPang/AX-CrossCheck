# PoC 2 · Claude Agent SDK 구독 호출

Python 3.12와 `uv`를 사용해요. 저장소 루트에서 실행하면 고정된 Python SDK와 패키지에 포함된 Claude Code 런타임을 사용해요.

```sh
uv run --script poc/claude_probe.py login
uv run --script poc/claude_probe.py status
uv run --script poc/claude_probe.py run --usage-credits-disabled
```

`login`이 브라우저를 열면 개인 Claude 계정으로 직접 로그인하고 동의해요. `status`에서 `claude.ai`, `firstParty`, 개인 플랜이 확인되어야 다음 단계로 진행돼요. Claude 설정 → 사용량에서 **추가 사용량 크레딧이 꺼져 있는지** 확인한 뒤에만 마지막 플래그를 지정해요. 이 플래그는 사용자의 확인을 전달해요. 앱은 계정 설정이나 청구 내역을 읽거나 변경하지 않아요. [개인 구독과 SDK](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) · [추가 사용량 크레딧](https://support.claude.com/en/articles/12429409-manage-usage-credits-for-paid-claude-plans)

브라우저가 자동으로 열리지 않거나 공식 로그인 화면이 수동 코드 입력을 안내하면, 자신의 로컬 터미널에서 아래 명령으로 **공식 Claude Code 로그인**을 실행해요. 브라우저가 안내한 코드는 공식 CLI의 입력란에서만 사용해요.

```sh
uv run --script poc/claude_probe.py login --terminal
```

Claude Agent SDK는 로컬 런타임을 실행하고, `SystemMessage(init)`에서 새 세션과 도구 상태를 알려줘요. `AssistantMessage`의 `TextBlock`에서 텍스트와 실제 모델을 모으고, 동일한 세션의 성공 `ResultMessage`가 도착하면 응답과 경과 시간을 출력해요. PoC 1에서는 Python이 Responses API에 직접 요청해 SSE를 읽었어요. PoC 2에서는 SDK가 런타임에서 온 구조화 메시지를 전달하며, Claude Chat에 있는 대화를 이어받을 때 쓰는 인터페이스는 제공하지 않아요. [Python SDK 레퍼런스](https://code.claude.com/docs/en/agent-sdk/python) · [SDK 세션](https://code.claude.com/docs/en/agent-sdk/sessions)

PoC 전용 `CLAUDE_CONFIG_DIR`과 매번 새 임시 작업 폴더를 사용해요. 설정 소스·자동 메모리·첨부 처리·세션 기록을 끄고, safe mode와 동기화 비활성화, `disableAllHooks`, `--disable-slash-commands`를 적용해요. 엄격한 빈 MCP 구성과 `tools=[]`, `disallowed_tools=["*"]`, `dontAsk`를 함께 사용해요. SDK 초기화에서 도구·MCP·스킬이 비어 있는지와 API 키 사용 여부를 점검하고, 플러그인 메타데이터는 개수만 기록해요. 로컬 런타임에 적용되는 조직의 관리 정책과 관리 훅은 safe mode에서도 남을 수 있어요. [SDK의 설정 범위](https://code.claude.com/docs/en/agent-sdk/claude-code-features#what-settingsources-does-not-control) · [safe mode 동작](https://code.claude.com/docs/en/debug-your-config) · [도구 권한](https://code.claude.com/docs/en/agent-sdk/permissions)

### 2026-12-12 실검증

Python Agent SDK 0.2.192와 번들 Claude Code 2.1.345에서 `claude.ai` OAuth, `firstParty`, Pro 플랜을 확인했어요. 사용자가 추가 사용량 크레딧이 꺼져 있다고 확인한 뒤, 고정 질문을 보내 `claude-sonnet-5-5`의 한 문장 답변과 `ResultMessage: success`를 받았어요. 전체 호출은 1.58초, SDK 보고 시간은 1511ms였어요. 초기화에서 도구·MCP·스킬 0개와 플러그인 메타데이터 4개를 확인했어요. 계정 화면의 사용량 변화는 미확인이에요. 인증 오류, 요청 제한, 타임아웃은 가상 응답으로 확인했어요.

### 계정 없이 테스트

```sh
PYTHONPATH=poc uv run --no-project --python 3.12 --with claude-agent-sdk==0.2.192 \
  python -m unittest discover -s poc/claude_tests -v
```
