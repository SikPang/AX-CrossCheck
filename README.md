# CrossCheck AI

CrossCheck AI는 일반 ChatGPT의 최초 답변을 독립적인 GPT 또는 Claude 답변과 비교 검증하는 개인용 프로젝트예요.

## 진행 상황

Day 3에서 도메인 모델과 오류 계약, `ProviderPort`, `MockProvider`를 구현했어요.

- Job 입력은 빈 컨텍스트와 질문의 UTF-8 8,192바이트 제한을 검사하고, 공백과 줄바꿈을 포함한 원문을 보존해요.
- 불변 모델로 성공·실패 결과의 일관성을 검사하고, Provider가 보고하지 않은 모델·추론 강도·토큰 사용량은 `None`으로 유지해요.
- 로컬 단위 테스트에서 Mock의 성공·실패, 호출자 타임아웃, 취소 전파를 확인했어요.

다음 단계는 Provider 선택, 실행 예산, 결과 검증을 담당하는 Orchestrator예요.

## 설치 및 실행

저장소 루트에서 실행해요. `uv python install 3.12`는 Python 3.12가 없을 때 실행해요. 현재 필요한 환경 변수는 없어요.

```sh
uv python install 3.12
uv sync --locked
uv run uvicorn app.main:app --reload
```

서버를 실행한 뒤 다른 터미널에서 `GET /health`를 호출하면 `200 OK`와 `{"status":"ok"}`를 받아요.

```sh
curl -i http://127.0.0.1:8000/health
```

## 테스트 및 코드 검사

```sh
uv run --locked pytest
uv run ruff check app tests
uv run ruff format --check app tests
```
