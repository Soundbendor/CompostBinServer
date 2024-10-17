from typing import Callable

from fastapi import FastAPI
from loguru import logger

from src.api.routes.segment_queue import run_segmentation


def start_app_handler(app: FastAPI) -> Callable:
    def startup() -> None:
        logger.info("Running app start handler.")
        run_segmentation()

    return startup


def stop_app_handler(app: FastAPI) -> Callable:
    def shutdown() -> None:
        logger.info("Running app shutdown handler.")

    return shutdown
