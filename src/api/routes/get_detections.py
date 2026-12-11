import json

from fastapi import APIRouter, Depends, HTTPException

from src.core import security

STORAGE_DIR = "/data/"

router = APIRouter()


@router.get(
    "/get_detections",
    description="Get results file for a given image",
)
def get_detections(
    file_name: str,
    device_id: str,
    authenticated: bool = Depends(security.validate_request),
):
    path = security.resolve_safe_media_path(
        STORAGE_DIR,
        device_id,
        file_name,
        allowed_extensions=security.ALLOWED_DETECTION_EXTENSIONS,
    )
    if not path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Requested detections file was not found.",
        )

    try:
        with open(path, encoding="utf-8") as f:
            loaded = json.load(f)
            data = json.loads(loaded) if isinstance(loaded, str) else loaded
    except (OSError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail="Detections file could not be parsed.",
        ) from exc

    if isinstance(data, dict):
        try:
            dets = [(k, x["confidence"]) for k, x in data.items()]
        except (AttributeError, KeyError, TypeError):
            dets = []
    else:
        dets = []

    return {"status": True, "detections": dets}
