import io
import json
import logging
import os
import zipfile
from datetime import datetime
from typing import Dict, List

import httpx
from dotenv import load_dotenv
from httpx import HTTPError

devmode = os.getenv("DEVMODE")

# TODO: Test if we can always use fastapi/api
if devmode:
    BASE_URL = "http://fastapi/api"
else:
    BASE_URL = "https://sb-binsight.dri.oregonstate.edu:30080/api"


class APIDriver:
    def __init__(self) -> None:
        self.client = httpx.Client(verify=False)
        self.api_key = self._get_api_key()
        self.header = {"token": self.api_key}
        self.deviceAlias = self._get_alias_mappings()

    def _get_api_key(self) -> str:
        load_dotenv("/run/secrets/streamlitAPIKey")
        return str(os.getenv("API_KEY"))

    def _get_alias_mappings(self) -> dict:
        with open("/run/secrets/deviceAliases", "r") as file:
            return json.load(file)

    def get_latest_detection(self, device_id: str) -> dict:
        return self.get_detection(device_id, 1)

    def get_detection(self, device_id: str, page: int):
        img_info = self._get_image_info(device_id, page)["items"]
        if len(img_info) > 0:
            # Terrible monkeypatch
            # If more than one image result returned, ensure we only get the first one
            if isinstance(img_info, list):
                img_info = img_info[0]
            file_name = self._get_img_path(img_info)
            img_path = self._get_image(device_id, file_name)
            img_info["file_name"] = img_path

            # Add date the image was taken into the info returned
            date = datetime.strptime(
                img_info["colorImage"].split("_")[1][:-4], "%Y-%m-%d--%H-%M-%S"
            )
            img_info["date"] = str(date)

            return img_info
        return None

    def get_device_list(self) -> Dict[str, str]:
        endpoint = f"{BASE_URL}/get_device_list"

        # Don't tell the user about a timeout just try again
        device_ids = []
        for _ in range(3):
            try:
                device_ids = self.client.get(endpoint, headers=self.header).json()[
                    "devices"
                ]
                break
            except httpx.ConnectTimeout:
                pass

        # If an alias exists for a given device we want to update the displayed key to show the alias but still map to the actal
        deviceIdDict = {}
        for i, id in enumerate(device_ids):
            if id in self.deviceAlias:
                deviceIdDict[f"{self.deviceAlias[id]} ({id})"] = id
            else:
                deviceIdDict[id] = id
        return deviceIdDict

    def get_detections(self, device_id: str, results_path: str) -> List[str]:
        endpoint = f"{BASE_URL}/get_detections"
        params = {"device_id": device_id, "file_name": results_path}
        detection_indices = self.client.get(
            endpoint, headers=self.header, params=params
        )
        detection_indices = detection_indices.json()
        return detection_indices["detections"]

    def _get_image_info(self, device_id: str, pageNumber: int = 1) -> dict:
        endpoint = f"{BASE_URL}/get_image_info"
        params = {
            "deviceID": device_id,
            "after_date": "2023-01-01",
            "after_time": "00:00:00",
            "page": pageNumber,
            "size": 1,
        }
        try:
            response = self.client.get(endpoint, params=params, headers=self.header)
            return response.json()
        except Exception as e:
            logging.error(f"Exception on endpoint {endpoint}: {e}")
            raise HTTPError("Failed to retrieve image info from API")

    def _get_image(self, device_id: str, img_name: str) -> str:
        endpoint = f"{BASE_URL}/get_images"
        params = {"deviceID": device_id}
        try:
            img_res = self.client.post(
                endpoint,
                params=params,
                headers=self.header,
                json=[img_name],
            )
            img_bin = io.BytesIO(img_res.content)
            img_path = f"/tmp/archive/{img_name}"
            self._extract_zip(img_bin)
            return img_path
        except Exception as e:
            logging.error(f"Exception on endpoint {endpoint}: {e}")
            raise HTTPError("Failure to retrieve images from API")

    def _extract_zip(self, img_b: io.BytesIO) -> None:
        z = zipfile.ZipFile(img_b)
        z.extractall("/tmp/archive")

    def _get_img_path(self, detect: dict) -> str:
        try:
            path = os.path.basename(detect["segmentImage"])
            if path == "null.png":
                return detect["colorImage"]
            return path
        except KeyError:
            return detect["colorImage"]
