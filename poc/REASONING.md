# PoC 2.1 · 구독 호출의 추론 강도

`--effort`를 지정하면 두 CLI가 [같은 숫자 추론 문제](reasoning_case.py)를 보내요. 기존처럼 옵션을 생략하면 asyncio 질문을 보내요. 숫자 문제의 유일한 해는 `(4, 1, 5, 3, 8, 9)`이고, 서로 다른 숫자 6개의 모든 순열로 교차 확인했어요. 웹 검색, MCP, LLM Provider 추상화는 이 비교에 사용하지 않아요.

## 설정과 의미

- **Reasoning Model**은 보이는 답변을 내기 전에 내부 추론 토큰을 사용할 수 있는 모델이에요. **Reasoning Effort**는 이 과정의 강도를 안내하는 설정이고, 토큰 사용량의 고정값이나 답변 길이를 뜻하지 않아요. OpenAI의 `usage.output_tokens_details.reasoning_tokens`는 `usage.output_tokens`에 포함된 추론 토큰의 세부 내역이에요. [OpenAI Reasoning](https://developers.openai.com/api/docs/guides/reasoning)
- **Thinking Budget**은 지원되는 Claude 모델에서 수치로 지정하는 수동 thinking 예산이에요. **Adaptive Thinking**은 Claude가 작업 난도와 effort를 바탕으로 사고량을 결정하는 방식이에요. Sonnet 5.5의 종량제 API는 Adaptive Thinking을 기본으로 하고 `budget_tokens`를 거절해요. Claude SDK의 `thinkingTokens`도 제공되는 경우 `outputTokens`에 포함돼요. [Claude Thinking](https://platform.claude.com/docs/en/build-with-claude/thinking) · [SDK 토큰 메타데이터](https://code.claude.com/docs/en/agent-sdk/python#resultmessage)

| 경로 | 요청 설정과 확인 방법 |
| --- | --- |
| OpenAI 일반 종량제 Responses API | `reasoning: {"effort": "high"}`. 공개 API의 모델별 허용값과 기본값을 따라요. GPT-6.1 Sol의 공개 API 기본값은 `medium`이에요. [OpenAI Reasoning](https://developers.openai.com/api/docs/guides/reasoning#reasoning-effort) |
| OpenAI 구독 OAuth Responses | 위와 같은 `reasoning.effort`를 보내고 `stream: true`, `store: false`를 유지해요. 공개 Responses 값과 계정 `/v1/models`의 광고값이 겹치는 경우만 보내요. 완료 이벤트의 `response.reasoning.effort`와 토큰 세부 내역을 확인해요. [구독 모델 조회](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference) · [구독 프리뷰 제한](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations) |
| Claude 일반 종량제 Messages API | `output_config.effort`로 조절해요. Sonnet 5.5는 5단계를 지원하고 공개 API 기본값은 `high`예요. [Claude Effort](https://platform.claude.com/docs/en/build-with-claude/effort) |
| Claude 구독 Agent SDK | `ClaudeAgentOptions(effort="high")`는 설치된 Python SDK에서 Claude Code `--effort high`로 전달돼요. SDK 초기화에서 계정 모델과 수준을 읽고, 허용된 값만 새 세션에 보내요. Claude Code에서 Sonnet 5.5의 기본값은 `medium`이에요. [Python SDK 옵션](https://code.claude.com/docs/en/agent-sdk/python) · [Claude Code effort 해석](https://code.claude.com/docs/en/model-config#adjust-effort-level) · [구독 사용](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan) |

## 계정 목록 조회 결과

GPT OAuth의 표시 모델은 `gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6.2-astra`, `gpt-6.1-terra`, `gpt-6.1-sol`, `gpt-6-astra`, `gpt-6-sol`, `gpt-6-luna`, `gpt-5.6-luna`였어요. 아홉 모델에 공통으로 광고되고 공개 Responses 필드에서 사용할 수 있는 값은 **`low`, `medium`, `high`, `xhigh`, `max`**예요. 카탈로그에는 `ultra`·`persistent`도 일부 보였지만, 이번 직접 Responses 호출의 허용값에는 포함하지 않았어요. GPT-6.1 Sol의 **구독 카탈로그상** 기본값은 `low`였어요. 옵션 미지정 호출의 실효 기본값을 이 표기로 단정할 수는 없어요.

Claude Pro의 SDK 0.2.192 / Claude Code 2.1.345는 `default`·`opus` → `claude-opus-5-5`, `fable` → `claude-fable-5-2`, `sonnet` → `claude-sonnet-5-5`, `haiku` → `claude-haiku-5-5`를 표시했어요. 다섯 항목 모두 **`low`, `medium`, `high`, `xhigh`, `max`**와 Adaptive Thinking을 광고했어요. 광고된 지원 범위는 계정 모델 목록이고, 실호출 결과는 비교에 사용한 모델에만 해당해요.

## 실행

```sh
uv run --script poc/siwc_probe.py models
uv run --script poc/siwc_probe.py run --model gpt-6.1-sol --effort high --plan-credits-disabled

uv run --script poc/claude_probe.py models
uv run --script poc/claude_probe.py run --model sonnet --effort high --usage-credits-disabled
```

마지막 플래그는 해당 계정에서 자동으로 추가 크레딧을 사용하는 설정이 꺼져 있는지 확인한 뒤 지정해요. 화면의 답변 길이나 경과 시간만으로 실효 effort를 확인하지 않아요. 응답이 effort를 보고하면 요청값과 비교하고, 미보고라면 요청 전달과 응답 성공까지만 확인해요.

## 실호출 결과

`gpt-6.1-sol`과 `claude-sonnet-5-5`는 강도별로 새 요청을 한 번씩 실행했고, 모두 `(4, 1, 5, 3, 8, 9)`를 답했어요. GPT는 `response.completed`의 effort가 요청값과 모두 일치했고, Claude는 `ResultMessage: success`와 사고 블록 1개를 각 실행에서 받았어요. Claude SDK의 일반 초기화·응답 메시지는 실효 effort를 보고하지 않았어요. 별도 재검증에서 공식 OpenTelemetry의 `claude_code.api_request.effort`와 `model`을 로컬 루프백에서 읽었고, 다섯 강도 모두 같은 모델에서 요청값과 일치했어요. 로컬 수집기는 두 필드만 유지했고 원문·나머지 속성은 저장하거나 외부로 보내지 않았어요. 아래 토큰과 경과 시간은 텔레메트리를 켜기 전 비교 실행에서 측정한 값이에요. [Claude 요청 이벤트](https://code.claude.com/docs/en/monitoring-usage#api-request-event)

| 요청 effort | GPT 응답 effort | GPT 추론 / 전체 출력 토큰 | GPT 경과 | Claude 사고 / 전체 출력 토큰 | Claude 경과 |
| --- | --- | ---: | ---: | ---: | ---: |
| `low` | `low` | 145 / 305 | 7.23초 | 293 / 581 | 4.99초 |
| `medium` | `medium` | 108 / 275 | 6.72초 | 376 / 617 | 4.78초 |
| `high` | `high` | 234 / 389 | 9.31초 | 375 / 668 | 5.17초 |
| `xhigh` | `xhigh` | 481 / 659 | 14.38초 | 574 / 933 | 6.60초 |
| `max` | `max` | 908 / 1079 | 23.35초 | 665 / 937 | 6.68초 |

실제 CLI에서 GPT `ultra`와 Claude `none`은 모델 호출 전에 거부됐어요. 자동화 테스트는 계정 목록에 광고되지 않은 강도 거절, 같은 논리 문제 전송, 완료 메타데이터와 토큰 수 해석도 검사해요. 계정 사용량 화면의 호출별 차감과 비교 대상 외 모델들의 각 강도는 실호출로 검증하지 않았어요.
