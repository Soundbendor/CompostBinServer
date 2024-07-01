from fastapi import APIRouter, Depends, HTTPException

from src.core import security
from src.core.database.db_driver import MongoDriver
from src.models.compost_scan import CompostScan

router = APIRouter()
db = MongoDriver()


@router.post(
    "/scan",
    description="Update database with sensor scan from compost bin",
)

# TODO -
def compost_scan(
    scan: CompostScan, authenticated: bool = Depends(security.validate_request)
):
    if db.insert_scan(scan):
        return {"status": True, "databaseInsert": True}
    raise HTTPException(status_code=500, detail="Failed to add database record")
    # return {"status": True, "databaseInsert": db.insert_scan(scan)}
