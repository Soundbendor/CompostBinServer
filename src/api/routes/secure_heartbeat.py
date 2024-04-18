from fastapi import APIRouter, Depends

from src.models.heartbeat import HeartbeatResult
from src.core import security

router = APIRouter()

@router.get("/secure_heartbeat", response_model=HeartbeatResult, name="secure heartbeat")
def get_hearbeat(authenticated: bool = Depends(security.validate_request)) -> HeartbeatResult:
    heartbeat = HeartbeatResult(is_alive=True)
    return heartbeat
