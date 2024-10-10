import json
import logging
import os
from typing import Annotated, List

import aiofiles
import httpx
from dotenv import load_dotenv
from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile

from src.core import security
from src.core.database.db_driver import MongoDriver
from src.models.compost_scan import CompostScan

router = APIRouter()
db = MongoDriver()
load_dotenv()
API_KEY = os.getenv("CV_API_KEY")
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

    # INFO: Temporairly, we need to run the database insert before
    # the image segmenation to ensure the database entry exists
    db_response = db.insert_scan(data)
    seg_queue(
        data["deviceID"], data["colorImage"], f"{OUTPUT_DIRECTORY}{data['deviceID']}"
    )
    # Write pydantic model to database
    if db_response:
        return {"status": True, "databaseInsert": True}
    raise HTTPException(status_code=500, detail="Failed to add database record")

    # TODO: Validate image sizing
    # TODO: Implement image segmentation


def seg_queue(device_id: str, img_name: str, output_dir: str) -> None:
    endpoint = "http://cn-m-1.hpc.engr.oregonstate.edu:34880/api/model/predict"
    files = {"img": open(f"{output_dir}{img_name}", "rb")}
    headers = {"token": API_KEY}
    # TODO: Async process images, leave them in queue in case of exception
    # TODO: Write segmented image file to disk
    with httpx.Client() as client:
        try:
            # Response should contain binary data for segmented image
            response = client.post(endpoint, headers=headers, files=files, timeout=20)
            timestamp = img_name.split("_")[1]
            seg_path = f"{output_dir}segmentImage_{timestamp}"
            pred_path = f"{output_dir}labels_{timestamp}"
            # Write image to disk
            # TODO: these should be async writes as well
            with open(seg_path, "wb") as img:
                img.write(response.content)
            # Save detections and mask coefficients to file
            with open(pred_path, "w") as file:
                json.dump(response.headers["detections"], file)
            # Update database record
            # TODO: Send seg results with this
            if not db.add_seg(device_id, img_name):
                logging.error("Error with add_seg function")

        except Exception as e:
            logging.error(f"Error on segmentation image upload route: {e}")
