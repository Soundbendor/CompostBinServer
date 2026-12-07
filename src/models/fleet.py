from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel


NameSource = Literal["openbalena_live", "openbalena_enrolled", "device_id"]


class FleetDeviceSummary(BaseModel):
    deviceID: str
    display_name: Optional[str] = None
    name_source: NameSource
    balena_uuid: Optional[str] = None
    is_online: Optional[bool] = None
    bme688_state: Optional[str] = None
    scan_count: int
    latest_scan_at: Optional[datetime] = None
    first_scan_at: Optional[datetime] = None
    latest_color_image: Optional[str] = None
    latest_total_weight: Optional[float] = None


class FleetSummaryResponse(BaseModel):
    status: bool = True
    devices: list[FleetDeviceSummary]
