from fastapi import APIRouter
from routes import compost_scan, heartbeat

api_router = APIRouter()
api_router.include_router(heartbeat.router, tags=["health"], prefix="/health")
api_router.include_router(compost_scan.router, tags=["compost_scan"], prefix="/scan")
