from fastapi import APIRouter, Depends
from typing import Annotated

from src.core.database.db_driver import MongoDriver
from src.core import security

router = APIRouter()
db = MongoDriver()


@router.post(
    "/upload_logs",
    description="Upload the docker logs from a given device",
)

# TODO - Do we want to return anything besides 200 or 404?
def upload_logs(
    deviceID: Annotated[str, "rPi Serial Number"],
    log: Annotated[str, "Docker logs"], 
    authenticated: bool = Depends(security.validate_request)
):
    db.insert_log(deviceID, log)
    return {"status": True}
