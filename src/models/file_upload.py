from typing import Annotated
from pydantic import BaseModel

from fastapi import File, UploadFile

class FileUpload(BaseModel):
    colorImageFile: UploadFile
    depthImageFile: UploadFile
    heatmapImageFile: UploadFile
    topologyMapFile: UploadFile
    voiceRecordingFile: UploadFile
