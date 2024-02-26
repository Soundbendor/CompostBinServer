from fastapi import APIRouter, Depends

from src.models.file_upload import FileUpload
from src.core import security

router = APIRouter()

@router.post(
    "/upload_files",
    description="Upload our data files to the server",
)

# TODO - Do we want to return anything besides 200 or 404?
def file_upload(
    scan: FileUpload, authenticated: bool = Depends(security.validate_request)
):
    return {
        "status": True,
        "colorImage": scan.colorImageFile.filename,
        "depthImage": scan.depthImageFile.filename,
        "heatmapImage": scan.heatmapImageFile.filename,
        "topologyMap": scan.topologyMapFile.filename,
        "voiceRecording": scan.voiceRecordingFile.filename
        }