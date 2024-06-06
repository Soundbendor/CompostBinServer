from fastapi import APIRouter, Depends
import os

from src.models.check_updates import CheckForUpdateResults
from src.core import security

router = APIRouter()

@router.get("/check_for_updates", response_model=CheckForUpdateResults, name="Check for updates")
def get_hearbeat(authenticated: bool = Depends(security.validate_request)) -> CheckForUpdateResults:
    updates = CheckForUpdateResults(lastUpdateTime=os.getenv("LAST_UPDATE_PUSHED", '-1'))
    return updates
