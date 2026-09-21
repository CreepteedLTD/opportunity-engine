import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import sessionmaker

from app.api.collection import router as collection_router
from app.api.health import router
from app.api.inbox import router as inbox_router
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
    application.include_router(collection_router)
    application.include_router(inbox_router)
    static = Path(__file__).parent / "static"
    application.mount("/static", StaticFiles(directory=static), name="static")

    @application.get("/", include_in_schema=False)
    def inbox():
        return FileResponse(static / "index.html")

    return application


app = create_app()
