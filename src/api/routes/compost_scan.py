from typing import Annotated, List

import aiofiles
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

    # TODO: Implement image segmentation
