"""FastAPI entry point.

    python -m app.main                 (host/port from config.json)
    uvicorn app.main:app --port 8070

API lives under /api, interactive docs at /docs. If frontend/dist exists it
is served at "/".
"""
from __future__ import annotations

import logging
import os
import threading
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core import config
from app import db
from app.api import generations, library, system, voices
from app.engines import get_engine
from app.services import voicepacks
from app.services.engine_manager import manager, startup_engine
from app.services.jobs import jobs

log = logging.getLogger("voiceclone")


def setup_logging() -> None:
    root = logging.getLogger()
    if any(isinstance(h, RotatingFileHandler) for h in root.handlers):
        return
    handler = RotatingFileHandler(config.LOGS_DIR / "app.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def _load_model_in_background() -> None:
    engine = get_engine(startup_engine())
    try:
        log.info("Loading model for engine '%s' ...", engine.name)
        manager.use(engine.name)
        log.info("Model ready on %s in %.1f s", engine.device, engine.load_seconds or 0)
    except Exception:
        log.exception("Model failed to load")


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    log.info("Voice Clone %s starting (data: %s)", config.APP_VERSION, config.DATA_DIR)
    db.init_db()
    voicepacks.import_folder()                   # voices copied from another computer (voice_import/)
    jobs.fail_stale_jobs()
    jobs.start()
    get_engine(startup_engine())                 # create the instance (cheap); weights load below
    if os.environ.get("VOICE_CLONE_PRELOAD", "1") != "0":
        threading.Thread(target=_load_model_in_background, name="model-loader", daemon=True).start()
    yield
    log.info("Voice Clone stopping: cancelling jobs and unloading the model")
    jobs.stop(wait_seconds=0)
    try:
        manager.unload_all()
    except Exception:
        log.exception("Could not unload the model cleanly")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Voice Clone API",
        version=config.APP_VERSION,
        description=config.CONSENT_NOTICE,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.CORS_ORIGINS,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        parts = []
        for err in exc.errors():
            field = ".".join(str(p) for p in err.get("loc", []) if p not in ("body", "query", "path"))
            parts.append(f"{field}: {err.get('msg')}" if field else str(err.get("msg")))
        return JSONResponse(status_code=422, content={"detail": "Invalid request. " + "; ".join(parts)})

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        log.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "Something went wrong on the server. See logs/app.log."})

    app.include_router(system.router)
    app.include_router(voices.router)
    app.include_router(generations.router)
    app.include_router(library.router)

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    async def api_not_found(path: str):
        raise HTTPException(404, f"No API endpoint at /api/{path}.")

    dist = config.FRONTEND_DIST
    if (dist / "index.html").exists():
        if (dist / "assets").exists():
            app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            file = (dist / path).resolve()
            if path and file.is_file() and dist.resolve() in file.parents:
                return FileResponse(file)
            return FileResponse(dist / "index.html")      # client-side routes
    else:
        @app.get("/", include_in_schema=False)
        async def root():
            return {"app": "Voice Clone", "version": config.APP_VERSION,
                    "message": "API is running. The UI is not built yet.", "docs": "/docs", "health": "/api/health"}

    return app


app = create_app()


def main() -> None:
    import uvicorn

    setup_logging()
    print(f"Voice Clone {config.APP_VERSION}  ->  http://{'127.0.0.1' if config.HOST == '0.0.0.0' else config.HOST}:{config.PORT}"
          f"   (docs: /docs){'   [LAN mode ON]' if config.ALLOW_LAN else ''}")
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="info")


if __name__ == "__main__":
    main()
