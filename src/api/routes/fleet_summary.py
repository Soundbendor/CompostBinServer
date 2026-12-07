from datetime import datetime, timezone
import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status

from src.core import security
from src.models.fleet import FleetDeviceSummary, FleetSummaryResponse
from src.services.balena_fleet import (
    BalenaDeviceRecord,
    BalenaFleetDirectory,
    get_balena_fleet_directory,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def get_fleet_db() -> Any:
    db = security.get_auth_db()
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable.",
        )
    return db


def get_fleet_directory() -> BalenaFleetDirectory:
    return get_balena_fleet_directory()


def _sort_key(item: FleetDeviceSummary) -> tuple[int, float, str]:
    dt = item.latest_scan_at
    if dt is None:
        return (1, 0.0, item.deviceID)
    if dt.tzinfo is None:
        ts = dt.replace(tzinfo=timezone.utc).timestamp()
    else:
        ts = dt.astimezone(timezone.utc).timestamp()
    return (0, -ts, item.deviceID)


@router.get(
    "/fleet_summary",
    response_model=FleetSummaryResponse,
    description=(
        "Return per-device scan aggregates joined with enrolled device records "
        "and live OpenBalena fleet metadata."
    ),
)
def get_fleet_summary(
    authenticated: bool = Depends(security.validate_request),
    db: Any = Depends(get_fleet_db),
    fleet_directory: BalenaFleetDirectory = Depends(get_fleet_directory),
) -> FleetSummaryResponse:
    try:
        scan_summaries = db.get_fleet_scan_summaries()
        enrolled_by_id = db.get_enrolled_devices_by_id()
    except Exception as exc:
        logger.error("Failed to load fleet summary from MongoDB (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error while loading fleet summary.",
        )

    snapshot = fleet_directory.get_snapshot()

    scans_by_id: dict[str, dict] = {
        str(row["deviceID"]): row for row in scan_summaries if row.get("deviceID")
    }

    all_device_ids: set[str] = (
        set(scans_by_id.keys())
        | set(enrolled_by_id.keys())
        | set(snapshot.by_serial.keys())
    )

    devices: list[FleetDeviceSummary] = []
    for device_id in all_device_ids:
        scan = scans_by_id.get(device_id)
        enrolled = enrolled_by_id.get(device_id)

        enrolled_uuid = enrolled.get("balena_uuid") if enrolled else None
        enrolled_name = enrolled.get("device_name") if enrolled else None
        scan_uuid = scan.get("latest_balena_uuid") if scan else None
        candidate_uuid = enrolled_uuid or scan_uuid

        balena_rec: Optional[BalenaDeviceRecord] = None
        if enrolled_uuid:
            balena_rec = snapshot.by_uuid.get(enrolled_uuid.strip().lower())
        if balena_rec is None and scan_uuid:
            balena_rec = snapshot.by_uuid.get(scan_uuid.strip().lower())
        if balena_rec is None:
            balena_rec = snapshot.by_serial.get(device_id)

        if balena_rec is not None:
            display_name = balena_rec.device_name or enrolled_name
            name_source = "openbalena_live"
            resolved_uuid = balena_rec.uuid
            is_online = balena_rec.is_online
            bme688_state = balena_rec.bme688_state
        elif enrolled_name:
            display_name = enrolled_name
            name_source = "openbalena_enrolled"
            resolved_uuid = candidate_uuid
            is_online = None
            bme688_state = None
        else:
            display_name = None
            name_source = "device_id"
            resolved_uuid = candidate_uuid
            is_online = None
            bme688_state = None

        devices.append(
            FleetDeviceSummary(
                deviceID=device_id,
                display_name=display_name,
                name_source=name_source,
                balena_uuid=resolved_uuid,
                is_online=is_online,
                bme688_state=bme688_state,
                scan_count=int(scan["scan_count"]) if scan else 0,
                latest_scan_at=scan.get("latest_scan_at") if scan else None,
                first_scan_at=scan.get("first_scan_at") if scan else None,
                latest_color_image=scan.get("latest_color_image") if scan else None,
                latest_total_weight=scan.get("latest_total_weight") if scan else None,
            )
        )

    devices.sort(key=_sort_key)
    return FleetSummaryResponse(status=True, devices=devices)
