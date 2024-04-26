from typing import List

from fastapi import APIRouter, Depends
from fastapi_pagination import Page, paginate

from src.core import security
from src.core.database.db_driver import MongoDriver

router = APIRouter()
db = MongoDriver()


@router.get(
    "/get_image_info",
    description="Get metadata about prior images and sensor scans",
)

# TODO: add time window with defaults
def get_image_info(
    deviceID: int,
    after_date: str = "2023-01-01",
    authenticated: bool = Depends(security.validate_request),
) -> Page[dict]:
    return paginate([x for x in db.read_scan(deviceID, after_date)])
