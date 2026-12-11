def main() -> None:
    """Run the dev server: `uv run llm-gateway`."""
    import uvicorn

    uvicorn.run("llm_gateway.main:app", host="127.0.0.1", port=8000, reload=True)
