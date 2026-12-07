from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from src.core import security

router = APIRouter()


def get_db() -> Any:
    db = security.get_auth_db()
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable.",
        )
    return db


@router.get("/get_device_list", description="Get a list of all device IDs")
def get_device_list(
    authenticated: bool = Depends(security.validate_request),
    db: Any = Depends(get_db),
):
    device_list = db.get_devices()
    if device_list is False:
        raise HTTPException(status_code=500, detail="Failed to retrieve device list")
    return {"status": True, "devices": device_list}
