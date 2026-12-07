from fastapi import APIRouter

from src.api.routes import (
    check_for_updates,
    compost_scan,
    detect_update,
    enroll,
    fleet_summary,
    get_detections,
    get_device_list,
    get_image_info,
    get_images,
    heartbeat,
    media,
    secure_heartbeat,
    segment_queue,
    update_annotation,
    update_transcription,
    upload_logs,
)

api_router = APIRouter()
api_router.include_router(heartbeat.router, tags=["health"], prefix="/health")
api_router.include_router(secure_heartbeat.router, tags=["health"], prefix="/health")
api_router.include_router(enroll.router, tags=["auth"], prefix="/auth")
api_router.include_router(compost_scan.router, tags=["compost_scan"])
api_router.include_router(fleet_summary.router, tags=["fleet"])
api_router.include_router(get_detections.router, tags=["get_detections"])
api_router.include_router(get_image_info.router, tags=["get_image_info"])
api_router.include_router(get_images.router, tags=["get_images"])
api_router.include_router(media.router, tags=["media"])
api_router.include_router(update_annotation.router, tags=["update_entry"])
api_router.include_router(update_transcription.router, tags=["update_entry"])
api_router.include_router(upload_logs.router, tags=["diagnostics"])
api_router.include_router(detect_update.router, tags=["diagnostics"])
api_router.include_router(check_for_updates.router, tags=["diagnostics"])
api_router.include_router(get_device_list.router, tags=["get_device_list"])
api_router.include_router(segment_queue.router, tags=["segment_queue"])
