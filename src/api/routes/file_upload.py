from fastapi import APIRouter, Depends, UploadFile
from typing import Annotated
from time import time, strftime, gmtime
import os

from src.core import security

OUTPUT_DIRECTORY = "/data/"

router = APIRouter()

@router.post(
    "/upload_files",
    description="Upload our data files to the server",
)

# TODO - Do we want to return anything besides 200 or 404?
async def file_upload(
    deviceID: str,
    colorImageFile: UploadFile,
    depthImageFile: UploadFile,
    heatmapImageFile: UploadFile,
    topologyMapFile: UploadFile,
    voiceRecordingFile: UploadFile,
    authenticated: bool = Depends(security.validate_request)
):
    
    listOfFiles = [colorImageFile, depthImageFile, heatmapImageFile, topologyMapFile, voiceRecordingFile]
    returnDict = {
        "colorImage": "",
        "depthImage": "",
        "heatmapImage": "",
        "topologyMap": "",
        "voiceRecording": "",
        "status": True,
    }

    outputDIR = f"{OUTPUT_DIRECTORY}{deviceID}/"

    listOfKeys = list(returnDict.keys())    
    currentTime = time()

    # Create a new folder for the given device ID
    if(not os.path.exists(outputDIR)):
        os.mkdir(outputDIR)

    # This loop is responsible for assiging system file names to the generic descriptor i.e "colorImage"
    for i, file in enumerate(listOfFiles):
        if file:
            # Carve out our file name without the file extension
            fileSplit = file.filename.split("/")
            file_name = fileSplit[len(fileSplit)-1].split(".")

            # Format our new file name with the time and then read the contents from the uploaded file and write them to our new file
            outputFile = strftime(f"{file_name[0]}_%Y-%m-%d--%H-%M-%S.{file_name[1]}",gmtime(currentTime))
            fileContents = await file.read()
            with open(f"{outputDIR}{outputFile}", "wb") as outFile:
                outFile.write(fileContents)
            returnDict[listOfKeys[i]] = outputFile
        else:
            returnDict["status"] = False

    return returnDict
