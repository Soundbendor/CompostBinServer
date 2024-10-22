from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from src.core import security
from src.core.database.db_driver import MongoDriver
from src.models.log_upload import LogUpload

router = APIRouter()
db = MongoDriver()


@router.post(
    "/upload_logs",
    description="Upload the docker logs from a given device",
)

# TODO - Do we want to return anything besides 200 or 404?
def upload_logs(
    log: LogUpload, authenticated: bool = Depends(security.validate_request)
):

    if db.insert_log(log):
        return {"status": True, "databaseInsert": True}
    raise HTTPException(status_code=500, detail="Failed to send log to database")
