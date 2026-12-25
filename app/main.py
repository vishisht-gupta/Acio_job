"""One FastAPI app serves everything: the API, the ops console and the customer chat."""
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app import brands, db
from app.agent.pii import LogFormatter
from app.api import chat, eval as eval_api, ops, webhooks
from app.config import settings
from app.jobs import Scheduler
from app.tms import demo

STATIC = Path(__file__).parent / "static"
access_log = logging.getLogger("access")


def setup_logging():
    handler = logging.StreamHandler()
    handler.setFormatter(LogFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().handlers = [handler]
    logging.getLogger().setLevel(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers = []  # use our masked handler
        logging.getLogger(name).propagate = True
    logging.getLogger("uvicorn.access").disabled = True  # it prints full URLs: chat links, searched names


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    db.init_db()
    with db.SessionLocal() as s:
        brands.seed(s)
    scheduler = Scheduler() if settings.scheduler_enabled else None
    if scheduler:
        scheduler.start()
    yield
    if scheduler:
        scheduler.stop()


app = FastAPI(title="Dellivery NDR Rescue", version="2.0", lifespan=lifespan)
for module in (eval_api, chat, ops, webhooks):
    app.include_router(module.router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
if settings.demo_tms:
    app.mount("/demo-tms", demo.switch_on())  # so that everybody can look up what was written


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Log the route pattern (/c/{token}), never the real URL with tokens and names in it."""
    started = time.monotonic()
    response = await call_next(request)
    route = request.scope.get("route")
    path = getattr(route, "path", None) or "(no route)"
    if path != "/healthz":
        access_log.info("%s %s -> %s in %d ms", request.method, path, response.status_code, (time.monotonic() - started) * 1000)
    return response


@app.get("/healthz")
async def healthz():
    """For the uptime pinger. It must not touch the database, or the database could never go to sleep."""
    return {"ok": True, "eval_hooks": settings.eval_hooks_enabled}


@app.get("/readyz")
def readyz():
    """For people: is the database reachable? Don't point a pinger at this one."""
    with db.SessionLocal() as s:
        s.execute(text("select 1"))
    return {"ok": True, "database": db.engine.dialect.name}


@app.get("/")
def root():
    return RedirectResponse("/console")


@app.get("/console")
def console():
    return FileResponse(STATIC / "console.html")
