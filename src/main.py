import logging

from fastapi import FastAPI
from fastapi.logger import logger
from fastapi_pagination import add_pagination

from src.api.router import api_router
from src.core.config import API_PREFIX, APP_NAME, APP_VERSION
from src.core.event_handlers import start_app_handler, stop_app_handler


def get_app() -> FastAPI:
    fast_app = FastAPI(title=APP_NAME, version=APP_VERSION)
    fast_app.include_router(api_router, prefix=API_PREFIX)

    fast_app.add_event_handler("startup", start_app_handler(fast_app))
    fast_app.add_event_handler("shutdown", stop_app_handler(fast_app))

    return fast_app


gunicorn_logger = logging.getLogger("gunicorn.error")
logger.handlers = gunicorn_logger.handlers
logger.setLevel(gunicorn_logger.level)

app = get_app()
add_pagination(app)
