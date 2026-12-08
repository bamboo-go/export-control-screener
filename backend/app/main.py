"""FastAPI アプリケーション。"""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.dossier_routes import router as dossier_router
from app.api.routes import router
from app.config import get_settings
from app.db import init_db
from app.logging_setup import setup_logging
from app.sanitize import safe_error_message

log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(_: FastAPI):
    setup_logging(get_settings().log_level)
    init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Export Control Screener (PoC)",
        lifespan=lifespan,
        # 本番では API ドキュメントを公開しない
        docs_url=None if settings.app_env == "prod" else "/api/docs",
        openapi_url=None if settings.app_env == "prod" else "/api/openapi.json",
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Mock-User", "X-Mock-Roles"],
        expose_headers=["Content-Disposition", "X-Content-SHA256"],
    )

    @app.middleware("http")
    async def request_id(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = rid[:64]
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        # 入力値そのもの（社名等）はエコーバックしない
        errors = [{"loc": e.get("loc"), "msg": e.get("msg"), "type": e.get("type")} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        rid = getattr(request.state, "request_id", "-")
        log.error("unhandled error request_id=%s path=%s: %s", rid, request.url.path, safe_error_message(exc))
        return JSONResponse(status_code=500, content={"detail": "internal error", "request_id": rid})

    app.include_router(router)
    app.include_router(dossier_router)
    return app


app = create_app()
