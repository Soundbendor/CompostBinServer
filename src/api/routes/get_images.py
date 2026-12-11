import io
import zipfile
from typing import Annotated, List

from fastapi import APIRouter, Depends, HTTPException, Response

from src.core import security

STORAGE_DIR = "/data/"
MAX_IMAGES_PER_REQUEST = 100

router = APIRouter()


@router.post(
    "/get_images",
    description="Get previous images uploaded from the compost bin",
)
def get_images(
    deviceID: Annotated[str, "rPi Serial Number"],
    image_names: List[str],
    authenticated: bool = Depends(security.validate_request),
):
    if not image_names or len(image_names) > MAX_IMAGES_PER_REQUEST:
        raise HTTPException(
            status_code=400,
            detail=f"image_names must contain between 1 and {MAX_IMAGES_PER_REQUEST} items.",
        )

    resolved_files = []
    for img_name in image_names:
        file_path = security.resolve_safe_media_path(
            STORAGE_DIR,
            deviceID,
            img_name,
            allowed_extensions=security.ALLOWED_SCAN_MEDIA_EXTENSIONS,
        )
        if not file_path.is_file():
            raise HTTPException(
                status_code=404,
                detail="Requested image file was not found.",
            )
        resolved_files.append((file_path, file_path.name))

    return _zipimgs(resolved_files)


def _zipimgs(resolved_files: list):
    archive_name = "archive.zip"
    s = io.BytesIO()
    with zipfile.ZipFile(s, "w") as zf:
        for file_path, arcname in resolved_files:
            zf.write(str(file_path), arcname)

    return Response(
        s.getvalue(),
        media_type="application/x-zip-compressed",
        headers={"Content-Disposition": f"attachment;filename={archive_name}"},
    )
