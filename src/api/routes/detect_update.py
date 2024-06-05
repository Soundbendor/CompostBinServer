from fastapi import APIRouter, Depends, Request, Header
from typing import Annotated
import os

from src.core import security

router = APIRouter()

@router.post(
    "/detect_update",
    description="Webhook utilized by Github to inform the API that an update has been pushed",
    dependencies=[Depends(security.validate_webhook_request)]
)

# TODO - Do we want to return anything besides 200 or 404?
async def detect_update(
    request: Request,
    x_github_event: str = Header(...),
):
    webhookBody = await request.json()
    
    # Set the last updated time to an environment variable 
    os.environ["LAST_UPDATE_PUSHED"] = str(webhookBody["repository"]["pushed_at"])
    return {"status": True}
