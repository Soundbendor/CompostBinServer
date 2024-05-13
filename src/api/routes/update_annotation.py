from typing import List, Annotated

from fastapi import APIRouter, Depends

from src.core import security
from src.core.database.db_driver import MongoDriver

router = APIRouter()
db = MongoDriver()


@router.post(
    "/update_annotation",
    description="Update an image record with an annotation provided from the app",
)
def update_annotation(
    deviceID: Annotated[str, "rPi Serial Number"],
    img_name: str,
    annotation: List[dict],
    authenticated: bool = Depends(security.validate_request),
):
    db.update_record(deviceID, img_name, annotation)
    return {"status": True}
