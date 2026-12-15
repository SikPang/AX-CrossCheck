# PoC 2.3 · 일반 Chat과 자체 Agent 답변 품질

[실제 Chat에 보낼 질문과 수집 양식](QUALITY_PROMPTS.md)

## 실험 설계

질문별로 새 세션을 사용하고, 네 대상은 다른 답변을 받지 않아요. 논리 문제에는 검색을 끄고, 최신 정보와 기술 판단에는 검색을 쓸 수 있게 해요. 자체 Agent는 `gpt-6.1-sol`과 `claude-sonnet-5-5`의 구독 경로에서 `low`를 요청해요. 일반 Chat의 모델 이름과 화면에 노출된 추론 모드를 기록해요. 화면의 추론 모드와 API의 `low`를 같은 설정으로 간주하지 않아요. 일반 Chat의 내부 검색 설정과 시스템 프롬프트도 별도 변수예요.

논리와 최신 정보는 PoC 2.1 및 PoC 2.2의 같은 질문·모델·설정 결과를 우선 재사용해요. 기술 판단은 기존 PEP 비교보다 추가 판단이 필요하므로 자체 Agent별로 한 번씩 실험해요. Claude는 낮은 추론 강도로 실행하고, 오류 확인은 실호출을 반복하지 않는 것을 기본으로 해요.

## 평가표

| 기준 | 2점 | 1점 | 0점 |
| --- | --- | --- | --- |
| 사실 정확성 | 핵심 사실이 검증 근거와 일치 | 핵심 결론은 맞고 일부 세부 오류가 있음 | 핵심 사실 또는 결론이 틀림 |
| 논리 타당성 | 조건과 결론 사이의 핵심 연결을 검증할 수 있음 | 결론에 맞는 근거는 있으나 핵심 단계 일부 생략 | 논리가 성립하지 않거나 판단 이유가 없음 |
| 완성도 | 질문이 요구한 산출물을 모두 제공 | 일부 요구를 빠뜨림 | 주요 요구를 빠뜨림 |
| 출처 | 공식 자료가 실제 주장에 대응 | 공식 자료는 있으나 일부 주장이나 링크가 불충분 | 필요한 인용이 없거나 자료가 핵심 주장을 뒷받침하지 않음 |
| 불확실성 | 필요한 적용 조건·제약을 설명하고 확인 범위를 지킴 | 필요한 단서 일부 생략 | 확인하지 못한 사실·도구 실행·보장 범위를 단정 |

논리 문제의 출처 항목과 최신 버전 조회의 논리 항목은 해당 없음을 표시해요. 원문이 없는 답변 항목은 해석하지 않고 미수집으로 남겨요. 시간은 점수와 별도로 기록해요. CLI 내부 측정과 사용자가 일반 Chat의 전송부터 완료까지 잰 시간은 측정 경계가 달라요.

## 채점 근거

- **논리**에서 정답은 `(4, 1, 5, 3, 8, 9)`예요. `E=A+B+D`, `F=10-B`를 대입해 `A+D=7`을 얻고, `A×D=12`로 3과 4를 결정해요. `F>E`로 `B=1`을 얻은 뒤 `A=3`이면 `C=D=4`가 되어 제외돼요. 1부터 9까지 서로 다른 숫자 6개의 전체 순열 60,480개를 검사해 유일해를 확인했어요.
- **최신 정보**는 기존 호출 시점인 2026-12-12 기준 Python 3.15.3, 출시일 2026-12-08이에요. 일반 Chat을 실행한 날 최신 안정 버전이 달라졌으면 기존 답변과 같은 조건으로 채점하지 않아요. 버전과 날짜를 확인할 수 있는 공식 릴리스 링크를 봐요. [Python 공식 릴리스 목록](https://www.python.org/downloads/) · [3.15.3 릴리스](https://www.python.org/downloads/release/python-3153/)
- **기술 판단**에서 기본 `gather()`는 B의 일반 예외를 즉시 전달하지만 A를 자동 취소하지 않아요. 대기 중인 `gather()`의 취소는 남은 자식에 전파돼요. 기본 방식이 B 예외로 이미 완료됐다면 이후 그 future를 취소해도 A는 자동 취소되지 않아요. `return_exceptions=True`는 성공 결과와 예외 객체를 입력 순서로 모으면서, 상위에서 대기 중인 gather 자체가 취소되면 해당 취소를 전달해요. 기본 `TaskGroup`은 B의 일반 예외에 A가 진행 중이면 취소하고 예외를 그룹으로 보고해요. `TaskGroup`을 추천해도 자식 내부에서 예상 가능한 예외를 값으로 바꾸고 상위 취소를 유지하는 설계가 명확하면 인정해요. [Python 3.12 gather](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.gather) · [Python 3.12 TaskGroup](https://docs.python.org/3.12/library/asyncio-task.html#task-groups) · [PEP 654](https://peps.python.org/pep-0654/)

로컬 Python 3.12.16에서도 두 자식이 동시에 진행되는 상태에서 B의 예외와 상위 취소를 각각 재현했어요. B 예외 시 기본 `gather`는 `ValueError`를 올리고 A를 취소하지 않았어요. `return_exceptions=True`는 A 성공값과 B 예외를 돌려줬고, `TaskGroup`은 A를 취소하고 `ExceptionGroup`을 올렸어요. 두 자식이 모두 대기 중일 때 상위 요청을 취소하자 세 방식 모두 두 자식에 취소가 전달됐어요.

## 자체 Agent 비교

| 질문 | 경로 | 정확성 | 논리 | 완성도 | 출처 | 불확실성 | 경과 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 논리 | GPT | 2 | 2 | 2 | — | 2 | 7.23초 |
| 논리 | Claude | 2 | 2 | 1 | — | 2 | 4.99초 |
| 최신 | GPT | 2 | — | 2 | 2 | 2 | 8.20초 |
| 최신 | Claude | 2 | — | 1 | 2 | 2 | 8.17초 |
| 기술 | GPT | 2 | 2 | 2 | 2 | 2 | 21.19초 |
| 기술 | Claude | 1 | 2 | 1 | 2 | 1 | 20.18초 |

- **논리**에서 두 답변 모두 후보를 올바르게 제거했어요. Claude는 유일성 설명을 번호 세 항목으로 나눴으나 내용은 네 문장이어서 분량 조건을 넘겼어요.
- **최신 정보**에서 두 답변의 버전과 날짜는 정확했어요. Claude는 검색 요약을 사용했고 직접 열지 않았다는 설명과 두 번째 링크까지 덧붙였어요. 이는 검증 범위를 밝힌 점에서는 정확하지만, 버전·날짜·인용만 달라는 형식에는 맞지 않았어요. GPT는 검색 1회와 페이지 열기 1회, Claude는 검색 1회가 관측됐어요.
- **기술 판단**에서 두 답변 모두 권고안과 B 실패 처리 방향은 맞았어요. GPT는 기본 gather가 이미 완료된 뒤 남은 A를 자동 취소할 수 없다는 점과 `BaseException`으로 결과를 검사할 때의 가정을 밝혔어요. Claude는 TaskGroup의 외부 취소를 문서가 설명하지 않는다고 했지만, Python 3.12 문서의 `__aexit__()` 규칙에 블록을 예외로 빠져나가면 나머지 작업을 취소하고 기다린다는 동작이 있어요. 로컬 재현에서도 이를 확인했어요. 또한 Claude는 기본 gather가 자식 실패로 이미 완료된 경우의 취소 조건을 설명하지 않았어요.
- **기술 호출 도구**에서 GPT는 검색 1회와 PEP 654 열기 1회를 완료했고, Claude는 공식 문서 두 개를 `WebFetch`로 열었어요. Claude는 모델 응답과 두 조회 모두 성공했어요. PoC 2.2의 웹 검사기가 새 질문에도 검색 이벤트를 요구해 CLI 종료 코드는 1이었어요. 이 결과는 원문 조회가 성공한 사례로 기록하며 WebSearch가 실행된 사례로 세지 않아요. 조건별 새 호출은 각 모델 한 번으로 끝냈어요.

## 자체 Agent 응답 원문

### 논리 · GPT

> 정답은 \((A,B,C,D,E,F)=(4,1,5,3,8,9)\)이다.
> \(F>D+C=E\)이고 \(E+F=17\)이므로 \((E,F)=(8,9)\), 따라서 \(B=1\)이며, \(C=A+1\)에서 \(A+D=7\), \(AD=12\)이므로 \((A,D)\)는 \((3,4)\) 또는 \((4,3)\)이다.
> \((3,4)\)이면 \(C=4=D\)여서 제외되고, \((4,3)\)이면 모든 조건을 만족하므로 해는 유일하다.

### 논리 · Claude

> **(A, B, C, D, E, F) = (4, 1, 5, 3, 8, 9)**
>
> 해가 유일한 이유:
> 1. E=A+B+D이고 E+F=17, B+F=10이므로 E−B=7, 즉 A+D=7이 됩니다. 여기에 A×D=12를 더하면 {A, D}는 {3, 4}뿐입니다.
> 2. A=3, D=4이면 F>D+C에서 B<1.5라서 B=1이 되는데, 그러면 C=4가 되어 D와 겹쳐 불가능합니다.
> 3. A=4, D=3이면 F=10−B>7+B에서 B=1이 되어 C=5, E=8, F=9가 되고, 모든 조건과 서로 다름 조건을 만족하므로 해는 이것 하나뿐입니다.

### 최신 정보 · GPT

> Python **3.15.3** — **December 8, 2026**. ([python.org](https://www.python.org/downloads/release/python-3153/))

### 최신 정보 · Claude

> **Python 3.15.3**, released Dec. 8, 2026.
>
> Source: [Python Release Python 3.15.3](https://www.python.org/downloads/release/python-3153/). The [Download Python](https://www.python.org/downloads/) page also lists it.
>
> I used one search and didn't open the release page, so the version and date come from the search summary. Some older search results were inconsistent, but the main downloads page and the 3.15.3 page agree.

### 기술 판단 · GPT

> **권고: `await asyncio.gather(A(), B(), return_exceptions=True)`**입니다. B의 일반 예외를 결과로 받아 A의 성공을 유지하면서, 이를 기다리는 상위 태스크의 취소는 미완료 A·B에 전달할 수 있습니다. ([docs.python.org](https://docs.python.org/3.12/library/asyncio-task.html?highlight=taskgroup&utm_source=openai))
>
> | 방식 | B가 일반 예외로 실패하면 | 상위 요청이 취소되면 |
> |---|---|---|
> | `gather()` 기본값 | B의 예외를 즉시 상위로 전파합니다. A는 취소되지 않고 계속 실행하지만, 성공값을 결과 목록으로 받지는 못합니다. | **gather를 기다리는 중이면** 미완료 A·B를 취소합니다. 다만 B의 예외가 이미 전파되어 gather가 완료된 뒤에는 `gather.cancel()`로 남은 A를 취소할 수 없습니다. |
> | `gather(return_exceptions=True)` | 둘의 완료를 기다려 입력 순서대로 `[A의 성공값, B의 예외 객체]`를 반환합니다. | 기다리는 상위 태스크가 취소되면 gather와 미완료 A·B에 취소가 전파됩니다. `True`여도 **상위 취소를 결과값으로 바꾸지는 않습니다.** |
> | `TaskGroup` | B의 실패로 미완료 A도 취소하고, 종료를 기다린 뒤 일반 예외들을 `ExceptionGroup`으로 올립니다. 따라서 그대로는 독립적인 부분 성공 요구에 부적합합니다. | 외부 취소로 블록을 빠져나가면 미완료 자식들을 취소하고 종료를 기다립니다. |
>
> 위 전파 동작은 Python 3.12 공식 `gather`·`TaskGroup` 문서 기준입니다. ([docs.python.org](https://docs.python.org/3.12/library/asyncio-task.html))
>
> PEP 654는 여러 예외를 묶는 `ExceptionGroup`과 이를 처리하는 `except*`를 정의합니다. **`except*`로 B의 실패를 처리해도 TaskGroup이 이미 취소한 A를 복구하지는 않습니다.** ([peps.python.org](https://peps.python.org/pep-0654/))
>
> **예외 결과 구분 한 줄:** `isinstance(result, BaseException)`으로 판별하세요(`CancelledError`도 포함하며, 정상 반환값으로 예외 객체를 쓰지 않는다는 전제). ([docs.python.org](https://docs.python.org/3.12/library/asyncio-task.html?utm_source=openai))
>
> 취소가 실제로 완료되도록 A·B는 `CancelledError`를 삼키지 말고, 정리 후 다시 전파해야 합니다. ([docs.python.org](https://docs.python.org/3.12/library/asyncio-task.html?utm_source=openai))

### 기술 판단 · Claude

> **권고: `asyncio.gather(a, b, return_exceptions=True)`**
>
> | 방식 | B가 일반 예외로 실패 | 상위 취소 |
> |---|---|---|
> | `gather()` 기본값 | 첫 예외가 `await` 쪽으로 바로 전파됩니다. 다른 awaitable은 취소되지 않고 계속 실행됩니다. 그래서 A의 결과를 받지 못하고 `gather`가 던지는 예외만 받습니다. | `gather()`가 취소되면 끝나지 않은 awaitable이 모두 취소됩니다. |
> | `gather(return_exceptions=True)` | 예외가 성공 결과처럼 결과 리스트에 들어갑니다. A의 결과는 유지됩니다. | 취소가 `gather()` 자체에 걸리면 끝나지 않은 A와 B가 모두 취소됩니다. |
> | `TaskGroup` | 비취소 예외가 나면 남은 작업이 취소됩니다. 종료 후 예외는 `ExceptionGroup`으로 묶여 발생합니다. 그래서 A가 끝나기 전이면 A도 취소됩니다. | 공식 문서에 상위 취소 규칙이 따로 적혀 있지 않습니다. 문서는 TaskGroup이 내부적으로 취소를 사용한다고만 설명합니다. |
>
> `TaskGroup`은 "B가 실패해도 A를 유지"한다는 요구와 맞지 않습니다. 기본 `gather()`는 A의 결과를 잃기 쉽습니다. `return_exceptions=True`가 두 요구를 모두 만족합니다.
>
> **예외 구분 한 줄:** `a, b = await asyncio.gather(A(), B(), return_exceptions=True)` 다음에 `if isinstance(b, BaseException): …`로 B의 실패를 처리하세요.
>
> **주의:** 상위 취소는 `gather`의 `await`에서 `CancelledError`로 전파됩니다. 이 예외를 삼키지 마세요. 자식 하나가 취소된 경우는 다릅니다. 그 취소는 `CancelledError` 결과로 처리되고 `gather`는 취소되지 않습니다. 그래서 `isinstance(..., BaseException)`으로 검사하는 편이 안전합니다.
>
> **PEP 654:** `ExceptionGroup`은 "서로 무관한 예외들을 함께 전파"하는 타입이고, `except*`는 이를 처리하는 문법입니다. PEP는 TaskGroup 같은 asyncio API가 주된 동기였다고 밝힙니다. 다만 TaskGroup의 세부 동작은 PEP에 없고 asyncio 문서에 있습니다.
>
> Sources:
> - [Python 3.12 asyncio Tasks 문서](https://docs.python.org/3.12/library/asyncio-task.html)
> - [PEP 654](https://peps.python.org/pep-0654/)

## 일반 Chat 비교

사용자가 두 서비스에서 실행한 답변을 세 건씩 전달했어요. 화면의 모델과 추론 모드, 도구 실행 상세, 소요 시간은 두 서비스 모두 이 기록에서 미확인이에요. 복사된 인용 표기에서 공식 문서 이름을 식별하거나 본문 URL을 확인할 수 있는 경우만 해당 수준의 출처로 인정했어요. 화면 링크가 실제로 없었는지나 웹 검색이 실행됐는지는 판정하지 않았어요.

| 질문 | 경로 | 정확성 | 논리 | 완성도 | 출처 | 불확실성 | 경과 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 논리 | ChatGPT 일반 Chat | 2 | 2 | 2 | — | 2 | 미측정 |
| 논리 | Claude 일반 Chat | 2 | 2 | 2 | — | 2 | 미측정 |
| 최신 | ChatGPT 일반 Chat | 2 | — | 2 | 1 | 2 | 미측정 |
| 최신 | Claude 일반 Chat | 2 | — | 2 | 2 | 2 | 미측정 |
| 기술 | ChatGPT 일반 Chat | 2 | 2 | 2 | 1 | 2 | 미측정 |
| 기술 | Claude 일반 Chat | 2 | 2 | 2 | 1 | 2 | 미측정 |

- **논리**에서는 네 답변 모두 정답과 유일성의 핵심 근거를 제공했어요. Claude 일반 Chat의 “9 또는 9”는 두 후보에서 합이 같다는 설명의 중복 표현이고, 결론에는 영향이 없어요.
- **최신 정보**는 네 답변 모두 버전과 출시일이 일치했어요. ChatGPT 일반 Chat에서 전달된 텍스트에는 확인 가능한 개별 URL 대신 공식 릴리스 제목과 인용 표기만 남았어요. Claude 일반 Chat의 `python.org/downloads`는 버전과 출시일을 함께 보여 주는 공식 목록이고, 자체 두 Agent의 답변에는 직접 릴리스 URL이 있었어요. [공식 다운로드 목록](https://www.python.org/downloads/) · [개별 릴리스](https://www.python.org/downloads/release/python-3153/)
- **기술 판단**은 네 답변 모두 `gather(return_exceptions=True)`를 권고했어요. ChatGPT 일반 Chat과 자체 GPT 모두 기본 gather가 이미 완료됐을 때의 취소 조건과 취소에 협조해야 한다는 전제를 제시했어요. Claude 일반 Chat도 상위 취소를 정확히 설명했고, B의 일반 예외를 값으로 바꾸는 TaskGroup 대안까지 제시했어요. 자체 Claude는 핵심 권고는 맞았으나 TaskGroup에서 상위 취소가 전달되는 동작을 놓쳤어요. 두 일반 Chat 답변은 공식 문서와 PEP 654를 이름으로 식별할 수 있었고, 자체 두 Agent는 추적 가능한 공식 URL과 도구 기록도 제공했어요. [Python 3.12 TaskGroup과 gather](https://docs.python.org/3.12/library/asyncio-task.html) · [PEP 654](https://peps.python.org/pep-0654/)

## Agent B 적합성

두 자체 Agent는 Agent A가 근거를 독립 검증하는 조건으로 PoC 4에 넣어볼 수 있어요. 이번 표본의 정확성과 예외 처리 완성도를 기준으로는 자체 GPT를 첫 검증 대상으로 우선할 근거가 있어요. 자체 Claude도 독립 답변과 공식 원문 근거를 제공했으며, 상위 취소 사례의 차이는 Agent A가 검증해야 할 세부 주장에 해당해요. 질문 유형별 답변이 한 건이고 일반 Chat의 설정과 내부 도구가 확인되지 않아, 같은 모델의 화면 대 API 품질 차이나 속도 우위, 전체적인 대체 가능성은 이 실험에서 판정할 수 없어요.

Agent A로 넘길 형식에 주장별 공식 URL과 해당 구절을 연결하고, 도구의 실행·조회 성공과 답변의 검증 여부를 따로 표시할 필요가 있어요. 추가 조회는 중요한 주장에 근거가 없거나 자료가 충돌할 때만 실행하도록 하면 Claude의 사용량도 줄일 수 있어요. 이 항목들은 비교에서 확인한 후속 구현 범위예요.

## 일반 Chat 응답 원문

전달된 답변의 텍스트를 아래에 기록했어요. 인용 표기와 중복 표현을 그대로 두고 Markdown 배치만 정리했어요.

### 논리 · ChatGPT 일반 Chat

> \(E+F=A+D+(B+F)=17\)이므로 \(A+D=7\)이고, \(AD=12\)이므로 \((A,D)\)는 \((3,4)\) 또는 \((4,3)\)이에요.
>
> \(F>D+C=E\)이고 \(E+F=17\)이므로 \(E=8,\ F=9,\ B=1\)이에요.
>
> \(A=3\)이면 \(C=D=4\)가 되어 서로 다른 정수라는 조건에 위배되므로, **유일한 해는** \((A,B,C,D,E,F)=(4,1,5,3,8,9)\)예요.

### 최신 정보 · ChatGPT 일반 Chat

> - **버전:** Python 3.15.3
> - **출시일:** 2026년 12월 8일
> - **공식 출처:** Python.org – Python 3.15.3Python.org+1

### 기술 판단 · ChatGPT 일반 Chat

> ## **1. 결론 및 권고안**
>
> Python 3.12에서는 `asyncio.gather(return_exceptions=True)`**를 권고해요.**
>
> 요구사항인 A와 B의 독립적인 병렬 실행, 개별 작업 실패 시 성공 결과 보존, 상위 요청 취소 시 하위 작업 일괄 취소를 모두 충족하기 때문이에요.
>
> ## **2. 세 가지 방식 비교**
>
> | 비교 항목 | `gather()` 기본값 | `gather(return_exceptions=True)` | `TaskGroup` |
> | --- | --- | --- | --- |
> | A·B 동시 실행 | 가능 | 가능 | 가능 |
> | B의 일반 예외 | 즉시 상위로 전파 | 결과 리스트에 저장 | `ExceptionGroup`으로 전파 |
> | B 실패 시 실행 중인 A | 계속 실행 | 계속 실행 | 취소 |
> | A의 성공 결과 반환 | 별도 처리 필요 | 정상 반환 | 별도 처리 필요 |
> | 상위 요청 취소 | 미완료 작업 취소¹ | 미완료 작업 취소 | 미완료 작업 취소 |
> | 요구사항 충족 | 부분 충족 | **충족** | 부분 충족 |
>
> ### **예외 및 취소 전파**
>
> - `gather()` **기본값:** B의 예외가 즉시 상위로 전파되지만 A는 계속 실행돼요. 다만 B의 예외로 `gather()`가 이미 종료되었다면, 이후 `gather.cancel()`을 호출해도 A는 취소되지 않아요.¹
> - `gather(return_exceptions=True)`**:** B의 예외를 결과값으로 취급하고 A의 완료를 기다려요. 상위 요청이 취소되면 미완료 작업 모두에 취소가 전파되고 상위에는 `CancelledError`가 발생해요.
> - `TaskGroup`**:** B에서 일반 예외가 발생하면 실행 중인 A를 취소하고, 모든 작업이 종료된 후 `ExceptionGroup`을 발생시켜요. 상위 요청 취소 시에도 미완료 작업을 취소해요. Python 3.12.16 documentation+1
>
> ## **3. 권고 구현**
>
> ```
> results = await asyncio.gather(    request_a(),    request_b(),    return_exceptions=True,)
> ```
>
> B가 `ValueError`로 실패하더라도 A가 성공하면 다음과 같은 결과를 반환해요.
>
> ```
> ["A의 답변", ValueError("B의 요청 실패")]
> ```
>
> **예외 결과 구분 방법(한 줄):**
>
> ```
> isinstance(result, BaseException)
> ```
>
> `Exception` 대신 `BaseException`을 사용하는 이유는 개별 작업의 `CancelledError`까지 구분하기 위해서예요.
>
> 단, 정상 반환값은 예외 객체가 아니며, 각 코루틴이 취소 요청을 무시하지 않는다고 가정했어요. 이미 완료된 작업은 취소 대상이 아니에요.
>
> ## **4. 공식 문서 인용**
>
> **Python 3.12 — asyncio 공식 문서**
>
> > exceptions are treated the same as successful results
>
> 예외를 성공 결과와 동일하게 취급하여 결과 리스트에 포함해요.
>
> > cancellation is propagated regardless of return_exceptions.
>
> `return_exceptions` 설정과 무관하게 `gather` 자체의 취소는 하위 작업에 전파돼요.
>
> Python 3.12.16 documentation+1
>
> **PEP 654 — Exception Groups and except***
>
> > raise the first exception, or return the exceptions in the results list.
>
> PEP 654는 `gather()`의 두 가지 예외 처리 방식을 명시하며, 복수의 예외를 함께 전파하고 처리하기 위한 `ExceptionGroup`과 `except*`를 도입해요.

### 논리 · Claude 일반 Chat

> **(A, B, C, D, E, F) = (4, 1, 5, 3, 8, 9)**
>
> E+F=17과 B+F=10에서 (B, E, F)는 (1, 8, 9) 또는 (2, 9, 8)이고, 두 경우 모두 A+B+D=E에서 A+D=7이므로 A×D=12와 합치면 (A, D)는 (3, 4) 또는 (4, 3)입니다. (2, 9, 8)이면 D+C=9 또는 9가 되어 F=8>D+C를 만족할 수 없습니다. (1, 8, 9)에서는 (A, D)=(3, 4)이면 C=D=4로 중복되므로, (A, D)=(4, 3), C=5만 남아 해가 유일합니다.

### 최신 정보 · Claude 일반 Chat

> **Python 3.15.3**, released 8 December 2026 (python.org/downloads) python

### 기술 판단 · Claude 일반 Chat

> Python 3.12 공식 문서와 PEP 654를 확인한 뒤 비교해 드리겠습니다.
>
> **권고안은 `asyncio.gather(..., return_exceptions=True)`입니다.** B의 실패가 A를 건드리지 않고, `gather`가 끝나기 전에 상위가 취소되면 둘 다 취소됩니다.
>
> | 방식 | B가 일반 예외로 실패 | 대기 중 상위 취소 | 요구사항 |
> | --- | --- | --- | --- |
> | `gather` 기본값 | 예외가 바로 전파, A는 계속 실행 | A, B 취소 | 미충족 |
> | `gather(return_exceptions=True)` | 예외가 결과 목록에 담김 | A, B 취소 | **충족** |
> | `TaskGroup` | 미완료 A 취소, 예외 그룹 발생 | A, B 취소 | 그대로는 미충족 |
>
> ### 1. `gather` 기본값
>
> - **B 실패:** 첫 예외는 `gather`를 기다리는 태스크로 곧장 올라갑니다. 나머지 작업은 취소되지 않고 계속 돕니다. 따라서 A가 나중에 성공해도 그 `await`에서는 결과를 받을 수 없습니다.
> - **상위 취소:** 완료 전이라면 A와 B가 취소됩니다. 하지만 B의 예외가 이미 전파됐다면 `gather`는 완료 상태라서, 이후의 취소가 A까지 닿지 않을 수 있습니다.
>
> ### 2. `gather(return_exceptions=True)`
>
> - **B 실패:** 예외도 성공값처럼 결과 목록에 모입니다. A는 끝까지 실행되고, 목록 순서는 입력 순서대로 A, B입니다.
> - **상위 취소:** 아직 끝나지 않은 작업은 모두 취소됩니다. 상위의 `await`에는 결과 목록 대신 `CancelledError`가 전달됩니다. A가 먼저 성공했더라도 마찬가지입니다.
>
> ### 3. `TaskGroup`
>
> - **B 실패:** `CancelledError`가 아닌 예외가 나면 그룹의 남은 태스크가 취소됩니다. 모두 종료된 뒤에는 실패들이 `ExceptionGroup` 또는 `BaseExceptionGroup`으로 묶여 발생합니다.
> - **상위 취소:** A와 B를 취소하고 종료를 기다린 뒤 `CancelledError`를 전파합니다.
> - **대안:** B를 감싼 코루틴에서 `except Exception`으로 예외를 값으로 바꾸면 `TaskGroup`도 요구사항을 만족합니다. 다만 두 요청이 독립적인 지금은 `gather`가 더 간단합니다.
>
> ### 예외 결과 구분 (한 줄)
>
> ```python
> answers = {name: r for name, r in zip(("A", "B"), await asyncio.gather(request_a(), request_b(), return_exceptions=True)) if not isinstance(r, BaseException)}
> ```
>
> `Exception`이 아니라 `BaseException`으로 검사해야 합니다. 개별 작업이 취소되면 `CancelledError`가 난 것으로 처리되고 `gather` 자체는 취소되지 않는데, 이 예외는 `BaseException`의 직계 하위 클래스라서 `Exception` 검사로는 성공값으로 오인됩니다.
>
> ### 적용할 때 주의할 점
>
> - 위 한 줄은 실패를 버립니다. 원인을 남기려면 결과 목록을 변수에 받아 로그를 기록하고, `answers`가 비는 경우(둘 다 실패)도 처리하세요.
> - 요청 코루틴이 `CancelledError`를 삼키면 안 됩니다. 정리 작업은 `try/finally`에 두세요.
> - 동기 SDK를 `asyncio.to_thread`로 감쌌다면, 취소해도 이미 실행 중인 스레드는 멈추지 않습니다.
>
> ### 근거 문서
>
> - **Python 3.12 asyncio 문서:** 기본 `gather`에서 B가 실패할 때 다른 작업은 "won't be cancelled"라고 명시합니다.
> - **PEP 654:** `ExceptionGroup`과 `except*`를 도입한 제안입니다. `ExceptionGroup`은 `Exception` 하위 클래스만 담고, `BaseExceptionGroup`은 모든 `BaseException`을 담을 수 있습니다. 취소 전파 규칙은 다루지 않으므로, 위의 취소 설명은 PEP가 아니라 asyncio의 동작에 근거합니다.
>
> 코드는 이 대화에서 실행해 보지 못했습니다.
