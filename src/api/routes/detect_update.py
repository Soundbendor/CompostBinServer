from fastapi import APIRouter, Depends, Request, Header
from typing import Annotated

from src.core import security

router = APIRouter()

@router.post(
    "/detect_update",
    description="Webhook utilized by Github to inform the API that an update has been pushed",
    dependencies=[Depends(security.validate_webhook_request)]
)

# TODO - Do we want to return anything besides 200 or 404?
def detect_update(
    request: Request,
    x_github_event: str = Header(...),
):
    
    return {"status": True, "isUpdate": True}
