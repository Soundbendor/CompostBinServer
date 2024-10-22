import io
import logging
import os
import zipfile
from typing import List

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

    def _get_api_key(self) -> str:
        load_dotenv("/run/secrets/streamlitAPIKey")
        return str(os.getenv("API_KEY"))

    def get_latest_detection(self, device_id: str) -> dict:
        img_info = self._get_image_info(device_id)["items"]
        # Terrible monkeypatch
        # If more than one image result returned, ensure we only get the first one
        if isinstance(img_info, list):
            img_info = img_info[0]
        file_name = self._get_img_path(img_info)
        img_path = self._get_image(device_id, file_name)
        img_info["file_name"] = img_path
        return img_info

    def get_device_list(self) -> List[str]:
        endpoint = f"{BASE_URL}/get_device_list"
        device_ids = self.client.get(endpoint, headers=self.header).json()["devices"]
        return device_ids

    def get_detections(self, device_id: str, results_path: str) -> List[str]:
        endpoint = f"{BASE_URL}/get_detections"
        params = {"device_id": device_id, "file_name": results_path}
        detection_indices = self.client.get(
            endpoint, headers=self.header, params=params
        ).json()
        return detection_indices["detections"]

    def _get_image_info(self, device_id: str) -> dict:
        endpoint = f"{BASE_URL}/get_image_info"
        params = {
            "deviceID": device_id,
            "after_date": "2023-01-01",
            "after_time": "00:00:00",
            "page": 1,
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
