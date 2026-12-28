"""FastAPI app factory. The routers it serves are listed in routers.py."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from constellation.api.routers import ROUTERS
from constellation.api.wiring import wire_runtime, wire_services
from constellation.shared.config import allowed_hosts, get_settings
from constellation.ui.web import words

UI_DIR = Path(__file__).resolve().parent.parent / "ui" / "web"


def create_app() -> FastAPI:
    app = FastAPI(title="Constellation")
    app.state.settings = get_settings()
    hosts = allowed_hosts()
    if hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    app.state.templates = _templates()
    app.state.backstage_repo_root = app.state.settings.backstage_repo_root  # None = writes refused

    wire_runtime(app)
    url = app.state.settings.database_url
    if url:
        wire_services(app, url)

    _add_root_routes(app)
    for router in ROUTERS:
        app.include_router(router)

    app.mount("/static", StaticFiles(directory=str(UI_DIR / "static"), check_dir=False), name="static")
    return app


def _templates() -> Jinja2Templates:
    templates = Jinja2Templates(directory=str(UI_DIR / "templates"))
    templates.env.filters.update(ago=words.ago, sure=words.sure)
    return templates


def _add_root_routes(app: FastAPI) -> None:
    @app.get("/", include_in_schema=False)
    def index() -> RedirectResponse:
        return RedirectResponse("/chat")

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}
