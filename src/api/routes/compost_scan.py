from fastapi import APIRouter, Depends

from src.core.database.db_driver import MongoDriver
from src.models.compost_scan import CompostScan
from src.core import security

router = APIRouter()
db = MongoDriver()


@router.post(
    "/api/model/detect",
    description="Send data from Jetson device to database",
)

# TODO - Do we want to return anything besides 200 or 404?
def compost_scan(
    scan: CompostScan, authenticated: bool = Depends(security.validate_request)
):
    db.insert_scan(scan)
    return {"status": True}
