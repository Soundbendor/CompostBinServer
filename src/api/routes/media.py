from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from src.core import security

STORAGE_DIR = "/data/"
CACHE_CONTROL_HEADER = "private, max-age=3600"

router = APIRouter()


def _resolve_media_type(file_path: Path) -> str:
    suffix = file_path.suffix.lower()
    if suffix in (".jpg", ".jpeg"):
        return "image/jpeg"
    if suffix == ".png":
        return "image/png"
    return "application/octet-stream"


@router.get(
    "/media/{deviceID}/{file_name}",
    description="Serve a single validated scan media file for a device",
)
def get_media_file(
    deviceID: str,
    file_name: str,
    authenticated: bool = Depends(security.validate_request),
) -> FileResponse:
    file_path = security.resolve_safe_media_path(
        STORAGE_DIR,
        deviceID,
        file_name,
        allowed_extensions=security.ALLOWED_SCAN_MEDIA_EXTENSIONS,
    )
    if not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Requested media file was not found.",
        )

    return FileResponse(
        path=str(file_path),
        media_type=_resolve_media_type(file_path),
        headers={"Cache-Control": CACHE_CONTROL_HEADER},
    )
