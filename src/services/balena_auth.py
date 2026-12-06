from dataclasses import dataclass
import logging
from typing import Optional
from urllib.parse import quote, urlsplit

import httpx

from src.core import config

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BalenaVerificationResult:
    status: str  # "verified", "unauthorized", or "upstream_error"
    device_name: Optional[str] = None
    detail: str = ""


def _normalize_api_url(api_url: str) -> str:
    candidate = api_url.strip().rstrip("/")
    if not candidate:
        raise ValueError("BALENA_API_URL cannot be empty")
    if "://" not in candidate:
        candidate = f"https://{candidate}"
    parsed = urlsplit(candidate)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise ValueError("BALENA_API_URL must be a valid HTTP(S) URL")
    return candidate


def verify_balena_device(
    balena_uuid: str,
    balena_api_key: str,
    *,
    api_url: Optional[str] = None,
    timeout: Optional[float] = None,
    client: Optional[httpx.Client] = None,
) -> BalenaVerificationResult:
    """
    Verify a device's BALENA_API_KEY against OpenBalena's /v6/device API.

    Because OpenBalena scopes a device-level BALENA_API_KEY to that single device,
    a 200 response returning the requested UUID proves fleet membership without
    giving FastAPI any standing OpenBalena credentials.
    """
    token = balena_api_key.strip()
    if not token:
        return BalenaVerificationResult(
            status="unauthorized", detail="Missing OpenBalena API key."
        )

    base_url = _normalize_api_url(api_url or config.BALENA_API_URL)
    request_timeout = (
        config.BALENA_API_TIMEOUT_SECONDS if timeout is None else timeout
    )
    # OpenBalena's PineJS OData parser rejects percent-encoded `$filter` / `$select`
    # (`%24filter`) with HTTP 400 Malformed URL, so build the query string directly.
    safe_uuid = quote(balena_uuid, safe="")
    endpoint = (
        f"{base_url}/v6/device"
        f"?$filter=uuid%20eq%20%27{safe_uuid}%27&$select=id,uuid,device_name"
    )
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
    }

    owns_client = client is None
    http_client = (
        httpx.Client(verify=True, timeout=request_timeout) if owns_client else client
    )
    try:
        response = http_client.get(endpoint, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning(
            "OpenBalena device verification failed due to transport error (%s).",
            type(exc).__name__,
        )
        return BalenaVerificationResult(
            status="upstream_error",
            detail="Unable to reach OpenBalena API for device verification.",
        )
    finally:
        if owns_client:
            http_client.close()

    if response.status_code in (401, 403):
        return BalenaVerificationResult(
            status="unauthorized",
            detail="OpenBalena rejected the device API key.",
        )

    if response.status_code >= 500:
        logger.warning(
            "OpenBalena device verification returned HTTP %d.", response.status_code
        )
        return BalenaVerificationResult(
            status="upstream_error",
            detail="OpenBalena API returned an upstream server error.",
        )

    if response.status_code != 200:
        logger.warning(
            "OpenBalena device verification returned unexpected HTTP %d.",
            response.status_code,
        )
        return BalenaVerificationResult(
            status="unauthorized",
            detail="OpenBalena device verification did not succeed.",
        )

    try:
        body = response.json()
    except ValueError:
        logger.warning("OpenBalena device verification returned invalid JSON.")
        return BalenaVerificationResult(
            status="upstream_error",
            detail="OpenBalena API returned an invalid response.",
        )

    records = body.get("d") if isinstance(body, dict) else None
    if not isinstance(records, list):
        logger.warning("OpenBalena device verification response missing 'd' list.")
        return BalenaVerificationResult(
            status="upstream_error",
            detail="OpenBalena API returned an unexpected payload.",
        )

    for record in records:
        if not isinstance(record, dict):
            continue
        record_uuid = str(record.get("uuid", "")).strip().lower()
        if record_uuid == balena_uuid.lower():
            raw_name = record.get("device_name")
            device_name = str(raw_name) if raw_name is not None else None
            return BalenaVerificationResult(
                status="verified",
                device_name=device_name,
            )

    return BalenaVerificationResult(
        status="unauthorized",
        detail="OpenBalena API key is not authorized for the requested device UUID.",
    )
