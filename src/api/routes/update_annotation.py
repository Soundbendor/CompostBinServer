from typing import Annotated, List

from fastapi import APIRouter, Depends, HTTPException

from src.core import security
from src.core.database.db_driver import MongoDriver
from src.models.annotation import Annotation

router = APIRouter()
db = MongoDriver()


@router.post(
    "/update_annotation",
    description="Update an image record with an annotation provided from the app",
)
def update_annotation(
    deviceID: Annotated[str, "rPi Serial Number"],
    img_name: str,
    annotation: list[Annotation],
    authenticated: bool = Depends(security.validate_request),
):
    if db.update_annotation(deviceID, img_name, annotation):
        return {"status": True}
    raise HTTPException(status_code=500, detail="Failed to add annotation to database")
