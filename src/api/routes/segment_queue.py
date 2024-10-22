import logging
from typing import List

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from src.api.routes.compost_scan import OUTPUT_DIRECTORY, segment_image
from src.core import security
from src.core.database.db_driver import MongoDriver
from src.models.compost_scan import CompostScan

router = APIRouter()
db = MongoDriver()


@router.post(
    "/segment_queue", description="Upload failed images to CV API for segmentation"
)
async def segment_queue(authenticated: bool = Depends(security.validate_request)):
    run_segmentation()


def run_segmentation():
    # First, check if the API is online. If not, return 503
    endpoint = "http://cn-m-1.hpc.engr.oregonstate.edu:34880/api/health/heartbeat"
    with httpx.Client() as client:
        response = client.get(endpoint)
        if not response.status_code == httpx.codes.OK:
            raise HTTPException(status_code=503, detail="HPC is offline.")
    # If the HPC is alive, get all of the unsegmented images in queue
    imgs = db.get_seg_queue()
    # Make sure the database is alive...
    if not imgs:
        logging.error("Error with retrieving segmentation queue...")
        return
    for img in imgs:
        # It's okay for this process to happen synchronously, since this entire endpoint is in a background thread
        output_dir = f"{OUTPUT_DIRECTORY}/{img['device_id']}"
        # If segment_image fails, break.
        logging.error(f"DEBUG: Segmenting {img['img_name']} at {output_dir}")
        if not segment_image(img["device_id"], img["img_name"], output_dir):
            img_err = f"{img['device_id']}/{img['img_name']}"
            logging.error(
                f"Failure with trying to segment {img_err}. Is the HPC online?"
            )
        else:
            # If successful, remove from queue
            db.pop_seg_queue(img["device_id"], img["img_name"])
