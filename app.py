"""Local dashboard. Only one benchmark can own the machine at a time."""

import copy
import json
import os
import re
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from arena import execute, make_run
from backends import BASE, inventory
from suite import CASES


@asynccontextmanager
async def lifespan(app):
    yield
    stop.set()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)
RUNS = Path(os.environ.get("ARENA_RUNS", BASE / "runs"))
REFERENCE = BASE / "examples/cpu-run.json"
lock = threading.Lock()
current = None
stop = threading.Event()


@app.middleware("http")
async def local(request: Request, call_next):
    if request.method == "POST" and (
        request.headers.get("origin", str(request.base_url).rstrip("/"))
        != str(request.base_url).rstrip("/")
        or request.headers.get("x-arena") != "1"
    ):
        return JSONResponse({"detail": "Use the local dashboard."}, status_code=403)
    result = await call_next(request)
    result.headers["Cache-Control"] = "no-store"
    result.headers["Content-Security-Policy"] = (
        "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
    )
    return result


class Options(BaseModel):
    models: list[str] = Field(min_length=1, max_length=6)
    categories: list[str] = Field(min_length=1, max_length=len(CASES))
    repeats: int = Field(default=1, ge=1, le=5)
    seed: int = Field(default=42, ge=0, le=2147483642)


@app.get("/api/catalog")
def catalog():
    return {"models": inventory(), "groups": {c: len(v) for c, v in CASES.items()}}


def label(run, identifier):
    return {
        "id": identifier,
        "date": run["started"],
        "state": run["state"],
        "count": len(run["models"]),
    }


@app.get("/api/history")
def history():
    with lock:
        live = current
    result = [label(live, live["id"])] if live else []
    for path in sorted(
        RUNS.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        if (
            path.is_symlink()
            or not re.fullmatch("[a-f0-9]{32}", path.stem)
            or live
            and path.stem == live["id"]
        ):
            continue
        try:
            result.append(label(json.loads(path.read_text("utf-8")), path.stem))
        except (ValueError, KeyError, TypeError, OSError):
            continue
    return result + [label(json.loads(REFERENCE.read_text("utf-8")), "reference")]


@app.get("/api/runs/{identifier}")
def report(identifier: str):
    with lock:
        if current and current["id"] == identifier:
            return current
    path = REFERENCE if identifier == "reference" else RUNS / (identifier + ".json")
    if (
        (identifier == "reference" or re.fullmatch("[0-9a-f]{32}", identifier))
        and path.is_file()
        and not path.is_symlink()
    ):
        return json.loads(path.read_text("utf-8"))
    raise HTTPException(404, "Unknown run")


def publish(run):
    global current
    snapshot = copy.deepcopy(run)
    with lock:
        current = snapshot


def worker(run):
    try:
        execute(run, lambda r: publish(r) if r["state"] == "running" else None, stop)
        path = RUNS / (run["id"] + ".json")
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(run, indent=2), encoding="utf-8")
        temp.replace(path)
    except Exception as exc:  # noqa: BLE001 - preserve partial results on adapter failure
        run.update(state="incomplete", error=str(exc)[:220])
    finally:
        publish(run)


@app.post("/api/runs", status_code=202)
def launch(settings: Options):
    global current
    try:
        run = make_run(
            settings.models,
            inventory(),
            settings.categories,
            settings.repeats,
            settings.seed,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    with lock:
        if current and current["state"] in ("queued", "running"):
            raise HTTPException(409, "Benchmark already running")
        RUNS.mkdir(parents=True, exist_ok=True)
        stop.clear()
        current = copy.deepcopy(run)
        threading.Thread(target=worker, args=(run,), daemon=False).start()
    return {"id": run["id"]}


@app.post("/api/runs/{identifier}/stop")
def cancel(identifier: str):
    with lock:
        if (
            not current
            or current["id"] != identifier
            or current["state"] not in ("queued", "running")
        ):
            raise HTTPException(409, "No matching active run")
        stop.set()
    return {"stopping": True}


app.mount("/", StaticFiles(directory=BASE / "web", html=True))
if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8004)
