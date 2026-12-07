import io
import json
import logging
import os
import re
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from dotenv import dotenv_values

BASE_URL = os.getenv("FASTAPI_BASE_URL", "http://fastapi/api").rstrip("/")
DEFAULT_API_KEY_FILE = "/run/secrets/streamlitAPIKey"
DEFAULT_DEVICE_ALIASES_FILE = "/run/secrets/deviceAliases"
MAX_MEDIA_BYTES = 25 * 1024 * 1024  # 25 MB safety bound against zip bombs

_TIMESTAMP_PATTERN = re.compile(r"_(\d{4}-\d{2}-\d{2}--\d{2}-\d{2}-\d{2})\.")

logger = logging.getLogger(__name__)


class APIDriverError(RuntimeError):
    """Safe, user-presentable API transport or payload error."""


def parse_capture_timestamp(filename: Optional[str]) -> str:
    """Extract capture timestamp from firmware filename and label it as UTC."""
    if not isinstance(filename, str) or not filename:
        return "Unknown timestamp"
    match = _TIMESTAMP_PATTERN.search(filename)
    if not match:
        return "Unknown timestamp"
    try:
        parsed = datetime.strptime(match.group(1), "%Y-%m-%d--%H-%M-%S")
        return parsed.strftime("%Y-%m-%d %H:%M:%S UTC")
    except ValueError:
        return "Unknown timestamp"


def _validate_archive_filename(name: str) -> str:
    if not isinstance(name, str):
        raise APIDriverError("Invalid media filename.")
    cleaned = name.strip()
    if (
        not cleaned
        or cleaned in (".", "..")
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or "\x00" in cleaned
    ):
        raise APIDriverError("Invalid media filename.")
    return cleaned


def extract_image_from_zip(
    zip_bytes: bytes, img_name: str, max_bytes: int = MAX_MEDIA_BYTES
) -> bytes:
    """Safely extract a single requested media file in memory without touching disk."""
    expected_name = _validate_archive_filename(img_name)

    try:
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            target_info: Optional[zipfile.ZipInfo] = None
            for info in zf.infolist():
                member_name = info.filename
                if (
                    member_name.startswith("/")
                    or member_name.startswith("\\")
                    or "/" in member_name
                    or "\\" in member_name
                    or ".." in member_name
                ):
                    raise APIDriverError("Unsafe archive entry rejected.")
                if member_name == expected_name:
                    target_info = info

            if target_info is None:
                raise APIDriverError("Requested media file was not present in archive.")

            if target_info.file_size > max_bytes:
                raise APIDriverError("Requested media file exceeds maximum allowed size.")

            raw = zf.read(target_info)
            if len(raw) > max_bytes:
                raise APIDriverError("Requested media file exceeds maximum allowed size.")
            return raw
    except zipfile.BadZipFile as exc:
        logger.error("Invalid ZIP archive returned by API (%s).", type(exc).__name__)
        raise APIDriverError("Invalid image archive received from server.") from exc


class APIDriver:
    def __init__(
        self,
        *,
        client: Optional[httpx.Client] = None,
        api_key_file: Optional[str] = None,
        aliases_file: Optional[str] = None,
        base_url: Optional[str] = None,
    ) -> None:
        self.base_url = (base_url or BASE_URL).rstrip("/")
        self.api_key_file = api_key_file or os.getenv(
            "STREAMLIT_API_KEY_FILE", DEFAULT_API_KEY_FILE
        )
        self.aliases_file = aliases_file or os.getenv(
            "DEVICE_ALIASES_FILE", DEFAULT_DEVICE_ALIASES_FILE
        )
        self.api_key = self._get_api_key()
        self.header = {"token": self.api_key}
        self.deviceAlias = self._get_alias_mappings()
        self.client = client or httpx.Client(
            timeout=httpx.Timeout(15.0, connect=5.0),
        )

    def close(self) -> None:
        self.client.close()

    def _get_api_key(self) -> str:
        env_values = dotenv_values(self.api_key_file)
        api_key = env_values.get("API_KEY") or os.getenv("API_KEY")
        if not isinstance(api_key, str) or not api_key.strip():
            raise RuntimeError("Missing required API_KEY configuration.")
        return api_key.strip()

    def _get_alias_mappings(self) -> Dict[str, str]:
        if not os.path.isfile(self.aliases_file):
            logger.warning(
                "Device aliases file not found at configured path; defaulting to empty map."
            )
            return {}
        try:
            with open(self.aliases_file, "r", encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, ValueError) as exc:
            logger.warning(
                "Failed to load device aliases (%s); defaulting to empty map.",
                type(exc).__name__,
            )
            return {}

        if not isinstance(data, dict):
            logger.warning("Device aliases file must be a JSON object; ignoring.")
            return {}

        return {
            str(k): str(v)
            for k, v in data.items()
            if isinstance(k, str) and isinstance(v, str)
        }

    def get_latest_detection(self, device_id: str) -> Optional[dict[str, Any]]:
        return self.get_detection(device_id, 1)

    def get_detection(self, device_id: str, page: int) -> Optional[dict[str, Any]]:
        payload = self._get_image_info(device_id, page)
        items = payload.get("items")
        if not isinstance(items, list) or len(items) == 0:
            return None

        img_info = dict(items[0])
        file_name = self._get_img_path(img_info)
        img_bytes = self._get_image(device_id, file_name)
        img_info["image_bytes"] = img_bytes
        img_info["file_name"] = file_name
        img_info["date"] = parse_capture_timestamp(img_info.get("colorImage"))
        return img_info

    def get_device_list(self) -> Dict[str, str]:
        endpoint = f"{self.base_url}/get_device_list"
        last_error: Optional[Exception] = None
        device_ids: List[str] = []

        for _ in range(3):
            try:
                response = self.client.get(endpoint, headers=self.header)
                response.raise_for_status()
                body = response.json()
                raw_devices = body.get("devices")
                if not isinstance(raw_devices, list):
                    raise APIDriverError("Unexpected device list response from server.")
                device_ids = [str(dev) for dev in raw_devices]
                last_error = None
                break
            except (httpx.HTTPError, ValueError) as exc:
                last_error = exc
                logger.warning(
                    "Attempt to fetch device list failed (%s).", type(exc).__name__
                )

        if last_error is not None:
            raise APIDriverError(
                "Unable to retrieve device list from API."
            ) from last_error

        device_id_dict: Dict[str, str] = {}
        for dev_id in device_ids:
            if dev_id in self.deviceAlias:
                device_id_dict[f"{self.deviceAlias[dev_id]} ({dev_id})"] = dev_id
            else:
                device_id_dict[dev_id] = dev_id
        return device_id_dict

    def get_detections(self, device_id: str, results_path: str) -> List[Any]:
        endpoint = f"{self.base_url}/get_detections"
        params = {"device_id": device_id, "file_name": results_path}
        try:
            response = self.client.get(endpoint, headers=self.header, params=params)
            response.raise_for_status()
            body = response.json()
            detections = body.get("detections", [])
            return detections if isinstance(detections, list) else []
        except (httpx.HTTPError, ValueError) as exc:
            logger.error(
                "Exception retrieving detection labels (%s).", type(exc).__name__
            )
            raise APIDriverError("Failed to retrieve detection labels from API.") from exc

    def _get_image_info(self, device_id: str, pageNumber: int = 1) -> dict[str, Any]:
        endpoint = f"{self.base_url}/get_image_info"
        params = {
            "deviceID": device_id,
            "after_date": "2023-01-01",
            "after_time": "00:00:00",
            "page": pageNumber,
            "size": 1,
        }
        try:
            response = self.client.get(endpoint, params=params, headers=self.header)
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, dict):
                raise APIDriverError("Unexpected scan metadata response from server.")
            return body
        except (httpx.HTTPError, ValueError) as exc:
            logger.error(
                "Exception retrieving image info (%s).", type(exc).__name__
            )
            raise APIDriverError("Failed to retrieve scan metadata from API.") from exc

    def _get_image(self, device_id: str, img_name: str) -> bytes:
        safe_name = _validate_archive_filename(img_name)
        endpoint = f"{self.base_url}/get_images"
        params = {"deviceID": device_id}
        try:
            img_res = self.client.post(
                endpoint,
                params=params,
                headers=self.header,
                json=[safe_name],
            )
            img_res.raise_for_status()
            return extract_image_from_zip(img_res.content, safe_name)
        except APIDriverError:
            raise
        except httpx.HTTPError as exc:
            logger.error("Exception retrieving image (%s).", type(exc).__name__)
            raise APIDriverError("Failed to retrieve image from API.") from exc

    def _get_img_path(self, detect: dict[str, Any]) -> str:
        # Automated CV segmentation masks are shelved; always load canonical colorImage.
        color_image = detect.get("colorImage")
        if not isinstance(color_image, str) or not color_image.strip():
            raise APIDriverError("Scan record is missing colorImage filename.")
        return os.path.basename(color_image.strip())
