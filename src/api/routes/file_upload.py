from fastapi import APIRouter, Depends, UploadFile, File

# from src.models.file_upload import FileUpload
from src.core import security

router = APIRouter()

@router.post(
    "/upload_files",
    description="Upload our data files to the server",
)

# TODO - Do we want to return anything besides 200 or 404?
def file_upload(
    colorImageFile: bytes = File(),
    depthImageFile: bytes = File(),
    heatmapImageFile: bytes = File(),
    topologyMapFile: bytes = File(),
    voiceRecordingFile: bytes = File(),
    authenticated: bool = Depends(security.validate_request)
):
    return {
        "status": True,
        "colorImage": colorImageFile.filename,
        "depthImage": depthImageFile.filename,
        "heatmapImage": heatmapImageFile.filename,
        "topologyMap": topologyMapFile.filename,
        "voiceRecording": voiceRecordingFile.filename
        }