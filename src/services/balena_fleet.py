from dataclasses import dataclass, field
import logging
import threading
from time import monotonic
from typing import Callable, Dict, Optional

import httpx

from src.core import config
from src.services.balena_auth import _normalize_api_url

logger = logging.getLogger(__name__)

_RPI_SERIAL_TAG = "RPI_SERIAL"
_BME688_STATE_TAG = "BME688_CALIBRATED_STATE"


@dataclass(frozen=True)
class BalenaDeviceRecord:
    uuid: str
    device_name: Optional[str] = None
    is_online: Optional[bool] = None
    last_connectivity_event: Optional[str] = None
    rpi_serial: Optional[str] = None
    bme688_state: Optional[str] = None


@dataclass(frozen=True)
class BalenaFleetSnapshot:
    by_uuid: Dict[str, BalenaDeviceRecord] = field(default_factory=dict)
    by_serial: Dict[str, BalenaDeviceRecord] = field(default_factory=dict)

    def lookup(
        self,
        *,
        balena_uuid: Optional[str] = None,
        device_id: Optional[str] = None,
    ) -> Optional[BalenaDeviceRecord]:
        if balena_uuid:
            normalized_uuid = balena_uuid.strip().lower()
            if normalized_uuid in self.by_uuid:
                return self.by_uuid[normalized_uuid]
        if device_id:
            normalized_serial = device_id.strip()
            if normalized_serial in self.by_serial:
                return self.by_serial[normalized_serial]
        return None


def _clean_optional_str(value: object) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _parse_fleet_payload(payload: object) -> Optional[BalenaFleetSnapshot]:
    records = payload.get("d") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        return None

    by_uuid: Dict[str, BalenaDeviceRecord] = {}
    by_serial: Dict[str, BalenaDeviceRecord] = {}

    for entry in records:
        if not isinstance(entry, dict):
            continue
        raw_uuid = _clean_optional_str(entry.get("uuid"))
        if not raw_uuid:
            continue
        uuid_lower = raw_uuid.lower()
        device_name = _clean_optional_str(entry.get("device_name"))
        raw_online = entry.get("is_online")
        is_online = raw_online if isinstance(raw_online, bool) else None
        last_connectivity_event = _clean_optional_str(
            entry.get("last_connectivity_event")
        )

        rpi_serial: Optional[str] = None
        bme688_state: Optional[str] = None
        raw_tags = entry.get("device_tag")
        if isinstance(raw_tags, list):
            for tag in raw_tags:
                if not isinstance(tag, dict):
                    continue
                tag_key = _clean_optional_str(tag.get("tag_key"))
                tag_value = _clean_optional_str(tag.get("value"))
                if tag_key == _RPI_SERIAL_TAG and tag_value is not None:
                    rpi_serial = tag_value
                elif tag_key == _BME688_STATE_TAG and tag_value is not None:
                    bme688_state = tag_value

        record = BalenaDeviceRecord(
            uuid=uuid_lower,
            device_name=device_name,
            is_online=is_online,
            last_connectivity_event=last_connectivity_event,
            rpi_serial=rpi_serial,
            bme688_state=bme688_state,
        )
        by_uuid[uuid_lower] = record
        if rpi_serial is not None:
            by_serial[rpi_serial] = record

    return BalenaFleetSnapshot(by_uuid=by_uuid, by_serial=by_serial)


class BalenaFleetDirectory:
    """Thread-safe TTL-cached reader for OpenBalena fleet device metadata."""

    def __init__(
        self,
        *,
        api_url: Optional[str] = None,
        api_key: Optional[str] = None,
        ttl_seconds: Optional[float] = None,
        timeout: Optional[float] = None,
        clock: Callable[[], float] = monotonic,
        client: Optional[httpx.Client] = None,
    ) -> None:
        self._api_url = api_url
        self._api_key = api_key
        self._ttl_seconds = ttl_seconds
        self._timeout = timeout
        self._clock = clock
        self._client = client
        self._lock = threading.Lock()
        self._snapshot = BalenaFleetSnapshot()
        self._expires_at: float = float("-inf")

    def invalidate(self) -> None:
        with self._lock:
            self._expires_at = float("-inf")

    def get_snapshot(self) -> BalenaFleetSnapshot:
        now = self._clock()
        with self._lock:
            if now < self._expires_at:
                return self._snapshot

            fetched = self._fetch_snapshot()
            if fetched is not None:
                self._snapshot = fetched
                ttl = (
                    config.BALENA_FLEET_CACHE_TTL_SECONDS
                    if self._ttl_seconds is None
                    else self._ttl_seconds
                )
                self._expires_at = self._clock() + max(0.0, float(ttl))
            return self._snapshot

    def find_device(
        self,
        *,
        balena_uuid: Optional[str] = None,
        device_id: Optional[str] = None,
    ) -> Optional[BalenaDeviceRecord]:
        return self.get_snapshot().lookup(
            balena_uuid=balena_uuid, device_id=device_id
        )

    def _fetch_snapshot(self) -> Optional[BalenaFleetSnapshot]:
        raw_key = (
            str(config.BALENA_READ_API_KEY)
            if self._api_key is None
            else str(self._api_key)
        )
        token = raw_key.strip()
        if not token:
            logger.warning(
                "BALENA_READ_API_KEY is not configured; returning cached/empty OpenBalena fleet directory."
            )
            return None

        try:
            base_url = _normalize_api_url(self._api_url or config.BALENA_API_URL)
        except ValueError as exc:
            logger.warning("Invalid BALENA_API_URL for fleet directory: %s", exc)
            return None

        request_timeout = (
            config.BALENA_API_TIMEOUT_SECONDS
            if self._timeout is None
            else self._timeout
        )
        # OpenBalena's PineJS OData parser rejects percent-encoded `$select`/`$expand`
        # (`%24select`), so build the query string directly.
        endpoint = (
            f"{base_url}/v6/device"
            "?$select=uuid,device_name,is_online,last_connectivity_event"
            "&$expand=device_tag($select=tag_key,value)"
        )
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }

        owns_client = self._client is None
        http_client = (
            httpx.Client(verify=True, timeout=request_timeout)
            if owns_client
            else self._client
        )
        try:
            response = http_client.get(endpoint, headers=headers)
        except httpx.HTTPError as exc:
            logger.warning(
                "OpenBalena fleet directory request failed (%s); returning cached snapshot.",
                type(exc).__name__,
            )
            return None
        finally:
            if owns_client:
                http_client.close()

        if response.status_code != 200:
            logger.warning(
                "OpenBalena fleet directory returned HTTP %d; returning cached snapshot.",
                response.status_code,
            )
            return None

        try:
            body = response.json()
        except ValueError:
            logger.warning(
                "OpenBalena fleet directory returned invalid JSON; returning cached snapshot."
            )
            return None

        snapshot = _parse_fleet_payload(body)
        if snapshot is None:
            logger.warning(
                "OpenBalena fleet directory response missing 'd' list; returning cached snapshot."
            )
            return None

        return snapshot


_directory_lock = threading.Lock()
_default_directory: Optional[BalenaFleetDirectory] = None


def get_balena_fleet_directory() -> BalenaFleetDirectory:
    global _default_directory
    with _directory_lock:
        if _default_directory is None:
            _default_directory = BalenaFleetDirectory()
        return _default_directory


def set_balena_fleet_directory(directory: Optional[BalenaFleetDirectory]) -> None:
    global _default_directory
    with _directory_lock:
        _default_directory = directory
