from fastapi import FastAPI
from fastapi_pagination import add_pagination
from fastapi_utils.tasks import repeat_every

from src.api.router import api_router
from src.api.routes.segment_queue import run_segmentation
from src.core.config import API_PREFIX, APP_NAME, APP_VERSION
from src.core.event_handlers import start_app_handler, stop_app_handler


def get_app() -> FastAPI:
    fast_app = FastAPI(title=APP_NAME, version=APP_VERSION)
    fast_app.include_router(api_router, prefix=API_PREFIX)

    fast_app.add_event_handler("startup", start_app_handler(fast_app))
    fast_app.add_event_handler("shutdown", stop_app_handler(fast_app))

    return fast_app


app = get_app()
add_pagination(app)


@app.on_event("startup")
@repeat_every(seconds=60 * 60 * 24)
def clear_seg_queue():
    run_segmentation()
