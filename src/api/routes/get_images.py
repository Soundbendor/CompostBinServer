import io
import os
import zipfile
from typing import List

from fastapi import APIRouter, Depends, Response

from src.core import security
from src.core.database.db_driver import MongoDriver
from src.models.heartbeat import HeartbeatResult

STORAGE_DIR = "/data/"

router = APIRouter()
db = MongoDriver()


@router.post(
    "/get_images",
    description="Get previous images uploaded from the compost bin",
)
def get_images(
    deviceID: str,
    image_names: List[str],
    authenticated: bool = Depends(security.validate_request),
):
    device_dir = f"{STORAGE_DIR}{deviceID}/"
    return _zipimgs(device_dir, image_names)


# TODO: change filename based on timestamp
def _zipimgs(device_dir, paths: List[str]):
    archive_name = "archive.zip"
    s = io.BytesIO()
    zf = zipfile.ZipFile(s, "w")

    for img_name in paths:
        zf.write(f"{device_dir}{img_name}", img_name)

    zf.close()
    response = Response(
        s.getvalue(),
        media_type="application/x-zip-compressed",
        headers={"Content-Disposition": f"attachment;filename={archive_name}"},
    )
    return response
