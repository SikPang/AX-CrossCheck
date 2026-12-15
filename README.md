# CrossCheck AI

CrossCheck AI는 일반 ChatGPT의 최초 답변을 독립적인 GPT 또는 Claude 답변과 비교 검증하는 개인용 프로젝트예요. 현재 Day 2 설계 단계이며, 로컬 FastAPI 서버에서 `/health`로 실행 환경을 확인할 수 있어요.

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
