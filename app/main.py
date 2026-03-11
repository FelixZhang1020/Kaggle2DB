from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.api.routes import router as api_router
from app.core.config import get_settings
from app.db.session import init_db

app = FastAPI(title="Kaggle2DB")

BASE_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "app" / "static")), name="static")
app.include_router(api_router)


@app.on_event("startup")
def on_startup() -> None:
    if get_settings().storage_configured:
        init_db()


def _page_context(request: Request, *, page_title: str, page_subtitle: str, active_page: str) -> dict:
    settings = get_settings()
    return {
        "request": request,
        "app_name": settings.app_name,
        "page_title": page_title,
        "page_subtitle": page_subtitle,
        "active_page": active_page,
        "storage_configured": settings.storage_configured,
    }


def _redirect_if_storage_unconfigured() -> RedirectResponse | None:
    if not get_settings().storage_configured:
        return RedirectResponse(url="/setup-storage", status_code=307)
    return None


@app.get("/setup-storage", response_class=HTMLResponse)
def setup_storage_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        "setup_storage.html",
        _page_context(
            request,
            page_title="Storage Setup",
            page_subtitle="Choose storage backend and connection details for first run.",
            active_page="setup_storage",
        ),
    )


@app.get("/", response_class=HTMLResponse)
def index(request: Request) -> HTMLResponse:
    redirect = _redirect_if_storage_unconfigured()
    if redirect:
        return redirect

    return templates.TemplateResponse(
        "index.html",
        _page_context(
            request,
            page_title="Process",
            page_subtitle="Run the ingestion workflow step-by-step.",
            active_page="process",
        ),
    )


@app.get("/ingestions", response_class=HTMLResponse)
def ingestions_page(request: Request) -> HTMLResponse:
    redirect = _redirect_if_storage_unconfigured()
    if redirect:
        return redirect

    return templates.TemplateResponse(
        "ingestions.html",
        _page_context(
            request,
            page_title="Ingestions",
            page_subtitle="Submit datasets and track ingestion execution status.",
            active_page="ingestions",
        ),
    )


@app.get("/datasets", response_class=HTMLResponse)
def datasets_page(request: Request) -> HTMLResponse:
    redirect = _redirect_if_storage_unconfigured()
    if redirect:
        return redirect

    return templates.TemplateResponse(
        "datasets.html",
        _page_context(
            request,
            page_title="Datasets",
            page_subtitle="Browse synced datasets and open table exploration.",
            active_page="datasets",
        ),
    )


@app.get("/explorer", response_class=HTMLResponse)
def explorer_page(request: Request) -> HTMLResponse:
    redirect = _redirect_if_storage_unconfigured()
    if redirect:
        return redirect

    return templates.TemplateResponse(
        "explorer.html",
        _page_context(
            request,
            page_title="Explorer",
            page_subtitle="Inspect source schema, tables, columns, and sampled rows.",
            active_page="explorer",
        ),
    )


@app.get("/catalog", response_class=HTMLResponse)
def catalog_page(request: Request) -> HTMLResponse:
    redirect = _redirect_if_storage_unconfigured()
    if redirect:
        return redirect

    return templates.TemplateResponse(
        "catalog.html",
        _page_context(
            request,
            page_title="DB Catalog",
            page_subtitle="Browse all database schemas, tables, and row data.",
            active_page="catalog",
        ),
    )


@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request) -> HTMLResponse:
    redirect = _redirect_if_storage_unconfigured()
    if redirect:
        return redirect

    return templates.TemplateResponse(
        "settings.html",
        _page_context(
            request,
            page_title="Settings",
            page_subtitle="Maintain source credentials linked to .env configuration.",
            active_page="settings",
        ),
    )
