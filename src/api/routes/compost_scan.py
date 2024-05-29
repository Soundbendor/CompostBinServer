from fastapi import APIRouter, Depends

from src.core.database.db_driver import MongoDriver
from src.models.compost_scan import CompostScan
from src.core import security

router = APIRouter()
db = MongoDriver()


@router.post(
    "/scan",
    description="Update database with sensor scan from compost bin",
)

# TODO - Do we want to return anything besides 200 or 404?
def compost_scan(
    scan: CompostScan, authenticated: bool = Depends(security.validate_request)
):

    return {"status": True, "databaseInsert":  db.insert_scan(scan)}
