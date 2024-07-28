from fastapi import APIRouter, Depends, HTTPException

from src.core import security
from src.core.database.db_driver import MongoDriver

router = APIRouter()
db = MongoDriver()


@router.get("/get_device_list", description="Get a list of all device IDs")
def get_device_list(authenticated: bool = Depends(security.validate_request)):
    device_list = db.get_devices()
    if device_list:
        return {"status": True, "devices": device_list}
    raise HTTPException(status_code=500, detail="Failed to retrieve device list")
