from fastapi import FastAPI

app = FastAPI(title="Dellivery NDR Rescue")


@app.get("/health")
def health() -> dict[str, str]:
    """Check the web process without waking Neon or calling external services."""
    return {"status": "ok"}
