from contextlib import asynccontextmanager
import os
from threading import Event, Thread

from fastapi import FastAPI

from poll_ndrs import poll_forever


@asynccontextmanager
async def lifespan(app: FastAPI):
    if os.getenv("POLLING_ENABLED") != "1":
        yield
        return

    # Use a single web process. The synchronous TMS client may wait for its budget.
    stop = Event()
    worker = Thread(
        target=poll_forever,
        args=(stop,),
        kwargs={"google_dns": os.getenv("NEON_GOOGLE_DNS") == "1"},
        name="ndr-poller",
        daemon=True,
    )
    worker.start()
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=2)


app = FastAPI(title="Dellivery NDR Rescue", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    """Check the web process without waking Neon or calling external services."""
    return {"status": "ok"}
