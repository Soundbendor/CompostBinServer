import io
import json
import logging
import math
import os
import re
from urllib.parse import quote
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from dotenv import dotenv_values

from models import BinSummary, ScanPage, ScanRecord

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


def _validate_device_id(device_id: str) -> str:
    if not isinstance(device_id, str):
        raise APIDriverError("Invalid device ID.")
    cleaned = device_id.strip()
    if (
        not cleaned
        or cleaned in (".", "..")
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or "\x00" in cleaned
    ):
        raise APIDriverError("Invalid device ID.")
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

    def _fetch_raw_device_ids(self) -> List[str]:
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

        return device_ids

    def get_device_list(self) -> Dict[str, str]:
        device_ids = self._fetch_raw_device_ids()
        device_id_dict: Dict[str, str] = {}
        for dev_id in device_ids:
            if dev_id in self.deviceAlias:
                device_id_dict[f"{self.deviceAlias[dev_id]} ({dev_id})"] = dev_id
            else:
                device_id_dict[dev_id] = dev_id
        return device_id_dict

    def get_fleet_summary(self) -> list[BinSummary]:
        """Fetch fleet device summaries with OpenBalena-first naming and legacy fallback."""
        endpoint = f"{self.base_url}/fleet_summary"
        try:
            response = self.client.get(endpoint, headers=self.header)
            if response.status_code in (404, 405):
                logger.info(
                    "Endpoint /fleet_summary returned %s; falling back to /get_device_list.",
                    response.status_code,
                )
                raw_ids = self._fetch_raw_device_ids()
                return [
                    BinSummary.from_api_dict(
                        {"deviceID": dev_id, "name_source": "device_id"},
                        self.deviceAlias,
                    )
                    for dev_id in raw_ids
                ]

            response.raise_for_status()
            body = response.json()
            raw_devices = body.get("devices") if isinstance(body, dict) else None
            if not isinstance(raw_devices, list):
                raise APIDriverError("Unexpected fleet summary response from server.")

            return [
                BinSummary.from_api_dict(item, self.deviceAlias)
                for item in raw_devices
                if isinstance(item, dict)
            ]
        except APIDriverError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            logger.error("Exception retrieving fleet summary (%s).", type(exc).__name__)
            raise APIDriverError("Unable to retrieve fleet summary from API.") from exc

    def get_scan_page(
        self,
        device_id: str,
        page: int = 1,
        size: int = 50,
        after_date: str = "2023-01-01",
        after_time: str = "00:00:00",
    ) -> ScanPage:
        """Fetch a paginated list of ScanRecord entries for a device."""
        endpoint = f"{self.base_url}/get_image_info"
        params = {
            "deviceID": device_id,
            "after_date": after_date,
            "after_time": after_time,
            "page": page,
            "size": size,
        }
        try:
            response = self.client.get(endpoint, params=params, headers=self.header)
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, dict):
                raise APIDriverError("Unexpected scan metadata response from server.")
            raw_items = body.get("items")
            if not isinstance(raw_items, list):
                raise APIDriverError("Unexpected scan items payload from server.")

            items = [
                ScanRecord.from_api_dict(item)
                for item in raw_items
                if isinstance(item, dict)
            ]
            total = int(body.get("total", len(items)) or 0)
            resp_page = int(body.get("page", page) or page)
            resp_size = int(body.get("size", size) or size)
            raw_pages = body.get("pages")
            if raw_pages is not None:
                pages = int(raw_pages)
            elif resp_size > 0 and total > 0:
                pages = math.ceil(total / resp_size)
            else:
                pages = 0

            return ScanPage(
                items=items,
                total=total,
                page=resp_page,
                size=resp_size,
                pages=pages,
            )
        except APIDriverError:
            raise
        except (httpx.HTTPError, ValueError, TypeError) as exc:
            logger.error("Exception retrieving scan page (%s).", type(exc).__name__)
            raise APIDriverError("Failed to retrieve scan metadata from API.") from exc

    def get_media_bytes(
        self,
        device_id: str,
        filename: str,
        max_bytes: int = MAX_MEDIA_BYTES,
    ) -> Optional[bytes]:
        """Fetch raw media bytes for a single file via GET /api/media/{device_id}/{filename}.

        Returns None when the modality is missing (HTTP 404). Falls back to
        POST /api/get_images when /api/media returns HTTP 405.
        """
        safe_device_id = _validate_device_id(device_id)
        safe_name = _validate_archive_filename(filename)
        endpoint = (
            f"{self.base_url}/media/"
            f"{quote(safe_device_id, safe='')}/{quote(safe_name, safe='')}"
        )

        try:
            response = self.client.get(endpoint, headers=self.header)
            if response.status_code == 404:
                return None
            if response.status_code == 405:
                return self._get_image_fallback(
                    safe_device_id, safe_name, max_bytes=max_bytes
                )

            response.raise_for_status()

            content_length = response.headers.get("content-length")
            if content_length is not None:
                try:
                    if int(content_length) > max_bytes:
                        raise APIDriverError(
                            "Requested media file exceeds maximum allowed size."
                        )
                except ValueError:
                    pass

            raw = response.content
            if len(raw) > max_bytes:
                raise APIDriverError(
                    "Requested media file exceeds maximum allowed size."
                )
            return raw
        except APIDriverError:
            raise
        except httpx.HTTPError as exc:
            logger.error("Exception retrieving media file (%s).", type(exc).__name__)
            raise APIDriverError("Failed to retrieve media file from API.") from exc

    def _get_image_fallback(
        self,
        device_id: str,
        safe_name: str,
        *,
        max_bytes: int = MAX_MEDIA_BYTES,
    ) -> Optional[bytes]:
        endpoint = f"{self.base_url}/get_images"
        params = {"deviceID": device_id}
        try:
            img_res = self.client.post(
                endpoint,
                params=params,
                headers=self.header,
                json=[safe_name],
            )
            if img_res.status_code == 404:
                return None
            img_res.raise_for_status()
            try:
                return extract_image_from_zip(
                    img_res.content, safe_name, max_bytes=max_bytes
                )
            except APIDriverError as exc:
                if "not present in archive" in str(exc):
                    return None
                raise
        except APIDriverError:
            raise
        except httpx.HTTPError as exc:
            logger.error("Exception retrieving media fallback (%s).", type(exc).__name__)
            raise APIDriverError("Failed to retrieve media file from API.") from exc

    def build_scan_bundle_zip(self, device_id: str, scan: ScanRecord) -> bytes:
        """Build an in-memory ZIP bundle of available visual/spatial media plus scan_metadata.json.

        Voice recordings (.wav) are intentionally omitted.
        """
        safe_device_id = _validate_device_id(device_id)
        candidate_files: list[str] = []
        seen: set[str] = set()

        for fname in (
            scan.color_image,
            scan.depth_image,
            scan.heatmap_image,
            scan.topology_map,
        ):
            if not isinstance(fname, str):
                continue
            cleaned = fname.strip()
            if not cleaned or cleaned.lower().endswith(".wav"):
                continue
            if cleaned not in seen:
                seen.add(cleaned)
                candidate_files.append(cleaned)

        buf = io.BytesIO()
        included_files: list[str] = []
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for fname in candidate_files:
                safe_name = _validate_archive_filename(fname)
                payload = self.get_media_bytes(safe_device_id, safe_name)
                if payload is not None:
                    zf.writestr(safe_name, payload)
                    included_files.append(safe_name)

            metadata: dict[str, Any] = (
                dict(scan.raw)
                if scan.raw
                else {
                    "deviceID": scan.device_id or safe_device_id,
                    "colorImage": scan.color_image,
                    "depthImage": scan.depth_image,
                    "heatmapImage": scan.heatmap_image,
                    "topologyMap": scan.topology_map,
                    "weight_delta": scan.weight_delta,
                    "total_weight": scan.total_weight,
                    "temperature": scan.temperature,
                    "humidity": scan.humidity,
                    "pressure": scan.pressure,
                    "iaq": scan.iaq,
                    "co2_eq": scan.co2_eq,
                    "tvoc": scan.tvoc,
                    "transcription": scan.transcription,
                    "hasCustomTranscription": scan.has_custom_transcription,
                    "userTrigger": scan.user_trigger,
                    "createdAt": scan.created_at.isoformat() if scan.created_at else None,
                    "lastModified": (
                        scan.last_modified.isoformat() if scan.last_modified else None
                    ),
                    "annotated": scan.annotated,
                    "app_annotation": scan.app_annotation,
                    "commitID": scan.commit_id,
                    "balena_uuid": scan.balena_uuid,
                }
            )
            metadata.pop("voiceRecording", None)
            metadata["bundle_included_files"] = included_files
            zf.writestr(
                "scan_metadata.json",
                json.dumps(metadata, indent=2, default=str).encode("utf-8"),
            )

        return buf.getvalue()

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
