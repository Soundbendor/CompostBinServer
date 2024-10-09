import json
import logging
import os
from time import gmtime, strftime, time
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, UploadFile

from src.core import security
from src.core.database.db_driver import MongoDriver
from src.services.detection_model import FoodWasteDetector, _center_crop, _scale_image

OUTPUT_DIRECTORY = "/data/"
# WARN: BAD, AWFUL, AND TERRIBLE
# REMOVE HARD-CODED API KEY
API_KEY = "3caa2383-35e5-4e88-a20e-b8d31b418955"

router = APIRouter()
db = MongoDriver()
# WARN: This is a nightmare!
# We are reconstructing the model every time an image is uploaded.
# This is very bad. We will move away from including CV inference
# in the route logic once the inference server is online on HPC.
model = FoodWasteDetector()


@router.post(
    "/upload_files",
    description="Upload our data files to the server",
)

# TODO - Do we want to return anything besides 200 or 404?
async def file_upload(
    deviceID: Annotated[str, "rPi Serial Number"],
    colorImageFile: UploadFile,
    depthImageFile: UploadFile,
    heatmapImageFile: UploadFile,
    topologyMapFile: UploadFile,
    voiceRecordingFile: UploadFile,
    authenticated: bool = Depends(security.validate_request),
):
    listOfFiles = [
        colorImageFile,
        depthImageFile,
        heatmapImageFile,
        topologyMapFile,
        voiceRecordingFile,
    ]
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

    # Check to make sure all files are there

    # Create a new folder for the given device ID
    if not os.path.exists(outputDIR):
        os.mkdir(outputDIR)

    # This loop is responsible for assiging system file names to the generic descriptor i.e "colorImage"
    for i, file in enumerate(listOfFiles):
        if file:
            # Carve out our file name without the file extension
            fileSplit = file.filename.split("/")
            file_name = fileSplit[len(fileSplit) - 1].split(".")

            # Format our new file name with the time and then read the contents from the uploaded file and write them to our new file
            outputFile = strftime(
                f"{file_name[0]}_%Y-%m-%d--%H-%M-%S.{file_name[1]}", gmtime(currentTime)
            )
            fileContents = await file.read()
            with open(f"{outputDIR}{outputFile}", "wb") as outFile:
                outFile.write(fileContents)
            returnDict[listOfKeys[i]] = outputFile
        else:
            # If a file is missing, we should throw an exception
            raise HTTPException(422, detail="Unprocessible - missing file")
            returnDict["status"] = False

    seg_queue(deviceID, returnDict["colorImage"], outputDIR)

    return returnDict
    # Overwrite image with scaled, cropped image
    # TODO: offload this to HPC
    # img = cv2.imread(f"{outputDIR}{returnDict['colorImage']}")
    # try:
    #     img = _scale_image(_center_crop(img, 480, 480))
    #     cv2.imwrite(f"{outputDIR}{returnDict['colorImage']}", img)
    # except AttributeError:
    #     raise HTTPException(500, detail="Corrupt Image")
    #

    # TODO: offload this to helper method
    # returnDict.update(
    #     {"segmentImage": results_name, "segmentResults": results_txt_name}
    # )

    # Save labels and Masks objects to database
    #   how to serialize masks?

    #     print(results)

    # WARN: Needless i/o call here


def seg_queue(deviceID: str, colorImagePath: str, outputDIR: str) -> None:
    endpoint = "http://cn-m-1.hpc.engr.oregonstate.edu:34880/api/model/predict"
    files = {"img": open(f"{outputDIR}{colorImagePath}", "rb")}
    headers = {"token": API_KEY}
    # TODO: Async process images, leave them in queue in case of exception
    # TODO: Write segmented image file to disk
    with httpx.Client() as client:
        try:
            # Response should contain binary data for segmented image
            response = client.post(endpoint, headers=headers, files=files, timeout=20)
            timestamp = colorImagePath.split("_")[1]
            seg_path = f"{outputDIR}segmentImage_{timestamp}"
            pred_path = f"{outputDIR}labels_{timestamp}"
            # Write image to disk
            with open(seg_path, "wb") as img:
                img.write(response.content)
            # Save detections and mask coefficients to file
            with open(pred_path, "w") as file:
                json.dump(response.headers["detections"], file)
            # Update database record
            # TODO: Send seg results with this
            if not db.add_seg(deviceID, colorImagePath):
                logging.error("Error with add_seg function")

        except Exception as e:
            logging.error(f"Error on segmentation image upload route: {e}")

    # TODO: update database field based on device id
