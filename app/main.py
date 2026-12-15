from fastapi import FastAPI

app = FastAPI(title="CrossCheck AI")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
