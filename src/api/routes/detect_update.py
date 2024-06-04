from fastapi import APIRouter, Depends
from typing import Annotated

from src.core import security

router = APIRouter()

@router.post(
    "/detect_update",
    description="Webhook utilized by Github to inform the API that an update has been pushed",
)

# TODO - Do we want to return anything besides 200 or 404?
def detect_update(
    authenticated: bool = Depends(security.validate_webhook_request)
):
    
    return {"status": True, "isUpdate": True}
