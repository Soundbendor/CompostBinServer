from typing import Annotated, List

from fastapi import APIRouter, Depends, HTTPException

from src.core import security
from src.core.database.db_driver import MongoDriver
from src.models.annotation import Annotation

router = APIRouter()
db = MongoDriver()


@router.post(
    "/update_transcription",
    description="Update the transcription of a given item",
)
def update_transcription(
    deviceID: Annotated[str, "rPi Serial Number"],
    img_name: str,
    transcription: str,
    authenticated: bool = Depends(security.validate_request),
):
    if db.update_transcription(deviceID, img_name, transcription):
        return {"status": True}
    raise HTTPException(status_code=500, detail="Failed to add annotation to database")
