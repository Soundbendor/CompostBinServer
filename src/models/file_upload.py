from typing import Annotated

from fastapi import File, UploadFile

class FileUpload():
    colorImageFile: UploadFile
    depthImageFile: UploadFile
    heatmapImageFile: UploadFile
    topologyMapFile: UploadFile
    voiceRecordingFile: UploadFile
