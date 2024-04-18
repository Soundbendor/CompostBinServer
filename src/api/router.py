from fastapi import APIRouter
from src.api.routes import compost_scan, heartbeat, file_upload, secure_heartbeat

api_router = APIRouter()
api_router.include_router(heartbeat.router, tags=["health"], prefix="/health")
api_router.include_router(secure_heartbeat.router, tags=["health"], prefix="/health")
api_router.include_router(compost_scan.router, tags=["compost_scan"])
api_router.include_router(file_upload.router, tags=["file_upload"])
