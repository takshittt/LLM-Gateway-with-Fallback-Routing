from fastapi import FastAPI

app = FastAPI(title="LLM Gateway", version="0.1.0")


@app.get("/")
async def root() -> dict:
    return {"message": "Hello from LLM Gateway"}


@app.get("/health")
async def health() -> dict:
    return {"status": "ok"}
