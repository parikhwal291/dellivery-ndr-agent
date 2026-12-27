from contextlib import asynccontextmanager
from datetime import datetime, timezone
import os
from threading import Event, Thread

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

import customer_chat
import ops_routes
import demo_desk
from eval_routes import router
from gemini import configured_model
from opt_out import RetryQueue
from outreach import OutreachQueue
from poll_ndrs import configured_api_key, poll_forever


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.model = configured_model()
    app.state.sessions = {}
    app.state.accounts = set()
    app.state.desk = ops_routes.DeskSessions()
    app.state.demo = demo_desk.DemoSessions()
    google_dns = os.getenv("NEON_GOOGLE_DNS") == "1"
    queue = app.state.retries = RetryQueue(google_dns=google_dns)
    outreach = app.state.outreach = OutreachQueue(google_dns=google_dns)
    stop = Event()
    workers = []
    if os.getenv("POLLING_ENABLED") == "1":
        workers.append(Thread(target=poll_forever, args=(stop,),
                              kwargs={"google_dns": google_dns, "outreach": outreach},
                              name="ndr-poller", daemon=True))
        try:
            queue.schedule(configured_api_key(), datetime.now(timezone.utc))
        except SystemExit:
            pass
    if workers or os.getenv("EVAL_ENABLED") == "1" or os.getenv("CHAT_WORKERS") == "1":
        if not workers and os.getenv("CHAT_WORKERS") == "1":
            try:
                queue.schedule(configured_api_key(), datetime.now(timezone.utc))
            except SystemExit:
                pass
        outreach.schedule(None, outreach.now())
        workers.append(Thread(target=outreach.run, name="chat-deadlines", daemon=True))
        workers.append(Thread(target=queue.run, name="stop-retries", daemon=True))
    for worker in workers:
        worker.start()
    try:
        yield
    finally:
        stop.set()
        outreach.close()
        queue.close()
        for worker in workers:
            worker.join(timeout=2)
        app.state.sessions.clear()


app = FastAPI(title="Dellivery NDR Rescue", lifespan=lifespan)
app.include_router(router)
app.include_router(customer_chat.router)
app.include_router(ops_routes.router)
app.include_router(demo_desk.router)
app.mount("/web", StaticFiles(directory=customer_chat.WEB), name="web")


@app.middleware("http")
async def eval_gate(request, call_next):
    if request.url.path.startswith(demo_desk.PREFIX + "/"):
        return await ops_routes.safe_response(request, call_next)
    if demo_desk.HEADER in request.headers:
        return JSONResponse({"detail": "Demo access only."}, status_code=403)
    if request.url.path.startswith("/api/chat/"):
        return await customer_chat.safe_response(request, call_next)
    if request.url.path.startswith("/api/ops/"):
        return await ops_routes.safe_response(request, call_next)
    if request.url.path.startswith("/api/eval/") and os.getenv("EVAL_ENABLED") != "1":
        return JSONResponse({"detail": "Not found"}, status_code=404)
    return await call_next(request)


@app.exception_handler(RequestValidationError)
async def safe_validation_error(request, exc):
    return JSONResponse({"detail": "Invalid request."}, status_code=422)


@app.get("/health")
def health() -> dict[str, str]:
    """Check the web process without waking Neon or calling external services."""
    return {"status": "ok"}
