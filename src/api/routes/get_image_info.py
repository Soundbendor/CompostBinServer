import logging
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi_pagination import Page
from fastapi_pagination.ext.pymongo import paginate

from src.core import security

router = APIRouter()
logger = logging.getLogger("uvicorn.error")


def get_db() -> Any:
    db = security.get_auth_db()
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable.",
        )
    return db


@router.get(
    "/get_image_info",
    description="Get metadata about prior images and sensor scans",
)
def get_image_info(
    deviceID: Annotated[str, "rPi Serial Number"],
    after_date: str = "2023-01-01",
    after_time: str = "00:00:00",
    authenticated: bool = Depends(security.validate_request),
    db: Any = Depends(get_db),
) -> Page[dict]:
    dt = datetime.strptime(f"{after_date}T{after_time}", "%Y-%m-%dT%H:%M:%S")
    return paginate(
        collection=db.scan_db["compost_entries"],
        query_filter={"deviceID": str(deviceID), "createdAt": {"$gt": dt}},
        filter_fields={
            "_id": 0,
            "colorImage": 1,
            "depthImage": 1,
            "heatmapImage": 1,
            "topologyMap": 1,
            "voiceRecording": 1,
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
            "hasCustomTranscription": 1,
            "userTrigger": 1,
            "createdAt": 1,
            "lastModified": 1,
            "commitID": 1,
            "deviceID": 1,
            "annotated": 1,
            "app_annotation": 1,
            "balena_uuid": 1,
        },
        sort={"createdAt": -1},
    )
