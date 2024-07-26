import logging
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi_pagination import Page, paginate
from fastapi_pagination.ext.pymongo import paginate

from src.core import security
from src.core.database.db_driver import MongoDriver

router = APIRouter()
db = MongoDriver()
logger = logging.getLogger("uvicorn.error")


@router.get(
    "/get_image_info",
    description="Get metadata about prior images and sensor scans",
)

# TODO: add time window with defaults
def get_image_info(
    deviceID: Annotated[str, "rPi Serial Number"],
    after_date: str = "2023-01-01",
    after_time: str = "00:00:00",
    authenticated: bool = Depends(security.validate_request),
) -> Page[dict]:
    dt = datetime.strptime(f"{after_date}T{after_time}", "%Y-%m-%dT%H:%M:%S")
    return paginate(
        collection=db.scan_db["compost_entries"],
        query_filter={"deviceID": str(deviceID), "createdAt": {"$gt": dt}},
        filter_fields={
            "_id": 0,
            "colorImage": 1,
            "segmentImage": 1,
            "segmentResults": 1,
            "weight_delta": 1,
            "total_weight": 1,
            "temperature": 1,
            "pressure": 1,
            "humidity": 1,
            "iaq": 1,
            "co2_eq": 1,
            "tvoc": 1,
            "transcription": 1,
            "deviceID": 1,
            "annotated": 1,
        },
        sort={"lastUpdated": -1},
    )
