import json
import logging
from typing import Annotated, List

import aiofiles
import httpx
from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile

from src.core import security
from src.core.database.db_driver import MongoDriver
from src.models.compost_scan import CompostScan

router = APIRouter()
db = MongoDriver()
OUTPUT_DIRECTORY = "/data/"


@router.post(
    "/scan",
    description="Update database with sensor scan from compost bin",
)
async def compost_scan(
    data: Annotated[CompostScan, Body()],
    files: Annotated[List[UploadFile], File()],
    authenticated: bool = Depends(security.validate_request),
):
    # Write all files to disk
    # Update database record
    # Async send HTTP request to HPC

    save_dir = f"{OUTPUT_DIRECTORY}{data.deviceID}"
    # Assume on database side filename is configured with timestamp
    for file in files:
        async with aiofiles.open(f"{save_dir}/{file.filename}", "wb") as out_file:
            while content := await file.read():
                await out_file.write(content)

    # Write pydantic model to database
    if db.insert_scan(data):
        return {"status": True, "databaseInsert": True}
    raise HTTPException(status_code=500, detail="Failed to add database record")

    # TODO: Validate image sizing
    # TODO: Implement image segmentation


def seg_queue(deviceID: str, colorImagePath: str, outputDIR: str) -> None:
    endpoint = "http://cn-m-1.hpc.engr.oregonstate.edu:34880/api/model/predict"
    files = {"img": open(f"{outputDIR}{colorImagePath}", "rb")}
    # TODO: Fix API key here!
    headers = {"token": API_KEY}
    # TODO: Async process images, leave them in queue in case of exception
    # TODO: Write segmented image file to disk
    with httpx.Client() as client:
        try:
            # Response should contain binary data for segmented image
            response = client.post(endpoint, headers=headers, files=files, timeout=20)
            timestamp = colorImagePath.split("_")[1]
            seg_path = f"{outputDIR}segmentImage_{timestamp}"
            pred_path = f"{outputDIR}labels_{timestamp}"
            # Write image to disk
            with open(seg_path, "wb") as img:
                img.write(response.content)
            # Save detections and mask coefficients to file
            with open(pred_path, "w") as file:
                json.dump(response.headers["detections"], file)
            # Update database record
            # TODO: Send seg results with this
            if not db.add_seg(deviceID, colorImagePath):
                logging.error("Error with add_seg function")

        except Exception as e:
            logging.error(f"Error on segmentation image upload route: {e}")
