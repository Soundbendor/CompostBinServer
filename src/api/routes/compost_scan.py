from typing import Annotated, List

import aiofiles
from fastapi import APIRouter, Depends, Form, HTTPException, UploadFile

from api.routes.file_upload import OUTPUT_DIRECTORY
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
def compost_scan(
    scan: CompostScan, authenticated: bool = Depends(security.validate_request)
):
    if db.insert_scan(scan):
        return {"status": True, "databaseInsert": True}
    raise HTTPException(status_code=500, detail="Failed to add database record")
    # return {"status": True, "databaseInsert": db.insert_scan(scan)}


async def compost_scan(data: Annotated[CompostScan, Form()], files: List[UploadFile]):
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

    # TODO: Implement image segmentation
