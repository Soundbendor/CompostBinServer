import json
import logging
import os
from typing import Annotated, Any, List, Optional

import aiofiles
import httpx
from dotenv import load_dotenv
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
)

from src.core import security
from src.core.database.db_driver import MongoDriver
from src.models.compost_scan import CompostScan

router = APIRouter()
_scan_db: Optional[Any] = None
load_dotenv()
API_KEY = os.getenv("CV_API_KEY")
OUTPUT_DIRECTORY = "/data"
CHUNK_SIZE = 1024 * 1024


def get_scan_db() -> Any:
    global _scan_db
    auth_db = security.get_auth_db()
    if auth_db is not None:
        return auth_db
    if _scan_db is None:
        _scan_db = MongoDriver()
    return _scan_db


@router.post(
    "/scan",
    description="Update database with sensor scan from compost bin",
)
async def compost_scan(
    files: List[Annotated[UploadFile, File()]],
    data: Annotated[CompostScan, Form()],
    background_tasks: BackgroundTasks,
    authenticated: bool = Depends(security.validate_request),
    db: Any = Depends(get_scan_db),
):

    # Validate declared visual/spatial media paths before writing anything to disk.
    expected_files = (
        data.colorImage,
        data.depthImage,
        data.heatmapImage,
        data.topologyMap,
    )
    validated_targets = {
        name: security.resolve_safe_media_path(
            OUTPUT_DIRECTORY,
            data.deviceID,
            name,
            allowed_extensions=security.ALLOWED_SCAN_MEDIA_EXTENSIONS,
        )
        for name in expected_files
    }
    save_dir = str(next(iter(validated_targets.values())).parent)
    os.makedirs(save_dir, exist_ok=True)

    # Asynchronously write validated visual/spatial files to disk.
    # Discard any legacy speech audio uploads without persisting them.
    try:
        for file in files:
            filename = (file.filename or "").strip()
            if filename not in validated_targets:
                if security.is_audio_upload(filename, file.content_type):
                    logging.warning(
                        "Discarding uploaded speech audio file for device %s.",
                        data.deviceID,
                    )
                    continue
                raise HTTPException(
                    status_code=400,
                    detail="Unexpected or unsupported uploaded file.",
                )

            target_path = validated_targets[filename]
            async with aiofiles.open(str(target_path), "wb") as out_file:
                while chunk := await file.read(CHUNK_SIZE):
                    await out_file.write(chunk)
    finally:
        for file in files:
            await file.close()

    # Dispatch image to HPC for inference
    db.push_seg_queue(data.deviceID, data.colorImage)
    background_tasks.add_task(
        segment_image, data.deviceID, data.colorImage, save_dir, db
    )

    # Insert record to database
    if db.insert_scan(data):
        return {"status": True, "databaseInsert": True}
    raise HTTPException(status_code=500, detail="Failed to add database record")


def segment_image(
    device_id: str,
    img_name: str,
    output_dir: str,
    db: Optional[Any] = None,
) -> bool:
    db = db or get_scan_db()
    endpoint = "http://cn-m-1.hpc.engr.oregonstate.edu:34880/api/model/predict"
    # Handle case where file does not exist
    try:
        files = {"img": open(f"{output_dir}/{img_name}", "rb")}
    except Exception as e:
        logging.error(
            f"WARN: Image {output_dir}/{img_name} not found. Immediate action needed - Check queue in MongoDB."
        )
        return False
    headers = {"token": API_KEY}
    with httpx.Client(headers=headers, timeout=60) as client:
        try:
            # Response should contain binary data for segmented image
            response = client.post(endpoint, files=files)
            timestamp = os.path.splitext(img_name.split("_")[1])[0]
            seg_path = f"{output_dir}/segmentImage_{timestamp}.jpg"
            pred_path = f"{output_dir}/labels_{timestamp}.json"
            # Write image to disk
            with open(seg_path, "wb") as img:
                img.write(response.content)
            # Save detections and mask coefficients to file
            with open(pred_path, "w", encoding="utf-8") as file:
                # dump UTF-8 encoded json file
                data = json.dumps(response.headers["detections"], ensure_ascii=False)
                file.write(data)
            # Update database record
            if not db.add_seg(device_id, img_name, pred_path):
                logging.error("Error with add_seg database routine")
            db.pop_seg_queue(device_id, img_name)
            return True
        except httpx.TimeoutException as e:
            logging.error(f"HPC might be down... {e}")
            return False
        except Exception as e:
            logging.error(f"Error on segmentation image upload route: {e}")
            return False
