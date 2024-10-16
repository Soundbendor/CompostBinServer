import json
import logging

import pandas as pd
from fastapi import APIRouter, Depends

from src.core import security

router = APIRouter()


@router.get(
    "/get_detections",
    description="Get results file for a given image",
)
def get_detections(
    file_name: str,
    device_id: str,
    authenticated: bool = Depends(security.validate_request),
):
    path = f"/data/{device_id}/{file_name}"
    # Load JSON file
    with open(path) as f:
        data = json.loads(json.load(f))
        logging.error(data)
        try:
            dets = [x["class"] for k, x in data.items()]
        except AttributeError as e:
            logging.error(e)
            dets = []
    return {"status": True, "detections": dets}
