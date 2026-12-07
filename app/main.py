import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import sessionmaker

from app.api.health import router
from app.api.imports import router as imports_router
from app.api.inbox import router as inbox_router
from app.api.opportunities import router as opportunities_router
from app.api.runs import router as runs_router
from app.api.shortlist import router as shortlist_router
from app.config import Settings
from app.database import build_engine
from app.logging import configure_logging


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        configure_logging(settings.log_level)
        engine = build_engine(settings)
        application.state.engine = engine
        application.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
        logging.getLogger(__name__).info("API started")
        try:
            yield
        finally:
            engine.dispose()
            logging.getLogger(__name__).info("API stopped")

    application = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
    application.include_router(router)
    application.include_router(runs_router)
    application.include_router(inbox_router)
    application.include_router(opportunities_router)
    application.include_router(shortlist_router)
    application.include_router(imports_router)
    static = Path(__file__).parent / "static"
    application.mount("/static", StaticFiles(directory=static), name="static")

    @application.get("/", include_in_schema=False)
    def home():
        return RedirectResponse("/opportunities")

    @application.get("/posts", include_in_schema=False)
    def posts():
        return FileResponse(static / "index.html")

    @application.get("/opportunities", include_in_schema=False)
    def opportunities():
        return FileResponse(static / "opportunities.html")

    @application.get("/shortlist", include_in_schema=False)
    def shortlist():
        return FileResponse(static / "shortlist.html")

    return application


app = create_app()
