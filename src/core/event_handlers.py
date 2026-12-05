from typing import Callable

from fastapi import FastAPI
from loguru import logger

from src.core import security


def start_app_handler(app: FastAPI) -> Callable:
    def startup() -> None:
        logger.info("Running app start handler.")
        db = security.get_auth_db()
        if db is not None:
            db.ensure_api_key_indexes()

    return startup


def stop_app_handler(app: FastAPI) -> Callable:
    def shutdown() -> None:
        logger.info("Running app shutdown handler.")

    return shutdown
