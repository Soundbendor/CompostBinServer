from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import math
import re
from typing import Any, Mapping, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

_CAPTURE_TIMESTAMP_RE = re.compile(r"_(\d{4}-\d{2}-\d{2}--\d{2}-\d{2}-\d{2})\.")

_OPENBALENA_SOURCES = frozenset({"openbalena_live", "openbalena_enrolled"})


def _as_utc(dt: datetime) -> datetime:
    """Normalize a naive or aware datetime to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_iso_datetime_utc(value: Any) -> Optional[datetime]:
    """Parse an ISO-8601 string or datetime into a timezone-aware UTC datetime."""
    if isinstance(value, datetime):
        return _as_utc(value)
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if cleaned.endswith("Z") or cleaned.endswith("z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    return _as_utc(parsed)


def _as_optional_float(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed):
        return None
    return parsed


def _as_optional_int(value: Any, default: int = 0) -> int:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_optional_str(value: Any) -> Optional[str]:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned if cleaned else None


def _as_optional_bool(value: Any) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    return None


def parse_capture_datetime_utc(filename: Optional[str]) -> Optional[datetime]:
    """Extract capture timestamp from a firmware filename as a timezone-aware UTC datetime."""
    if not isinstance(filename, str) or not filename:
        return None
    match = _CAPTURE_TIMESTAMP_RE.search(filename)
    if not match:
        return None
    try:
        parsed = datetime.strptime(match.group(1), "%Y-%m-%d--%H-%M-%S")
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc)


def format_timestamp(
    dt: Optional[datetime], tz_name: str = "America/Los_Angeles"
) -> str:
    """Format a datetime in the requested IANA timezone (falling back to UTC if invalid)."""
    if dt is None:
        return "Unknown"
    utc_dt = _as_utc(dt)
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, KeyError, ValueError):
        tz = timezone.utc
    local_dt = utc_dt.astimezone(tz)
    return local_dt.strftime("%Y-%m-%d %H:%M:%S %Z")


def format_relative_age(
    dt: Optional[datetime], now: Optional[datetime] = None
) -> str:
    """Return a concise human-readable relative age such as '5m ago' or '3d ago'."""
    if dt is None:
        return "Unknown"
    ref_now = _as_utc(now) if now is not None else datetime.now(timezone.utc)
    dt_utc = _as_utc(dt)
    delta_seconds = (ref_now - dt_utc).total_seconds()
    if delta_seconds < 60:
        return "just now"
    if delta_seconds < 3600:
        return f"{int(delta_seconds // 60)}m ago"
    if delta_seconds < 86400:
        return f"{int(delta_seconds // 3600)}h ago"
    if delta_seconds < 86400 * 30:
        return f"{int(delta_seconds // 86400)}d ago"
    if delta_seconds < 86400 * 365:
        return f"{int(delta_seconds // (86400 * 30))}mo ago"
    return f"{int(delta_seconds // (86400 * 365))}y ago"


def classify_iaq(iaq: Optional[float]) -> tuple[str, str]:
    """Classify a Bosch BSEC IAQ index (0-500) into (band_label, severity_color)."""
    val = _as_optional_float(iaq)
    if val is None or val < 0:
        return ("Unknown", "gray")
    if val <= 50:
        return ("Excellent", "green")
    if val <= 100:
        return ("Good", "green")
    if val <= 150:
        return ("Lightly Polluted", "orange")
    if val <= 200:
        return ("Moderately Polluted", "orange")
    if val <= 250:
        return ("Heavily Polluted", "red")
    if val <= 350:
        return ("Severely Polluted", "red")
    return ("Extremely Polluted", "violet")


def celsius_to_fahrenheit(c: Optional[float]) -> Optional[float]:
    """Convert Celsius to Fahrenheit, returning None for missing or non-finite values."""
    val = _as_optional_float(c)
    if val is None:
        return None
    return (val * 9.0 / 5.0) + 32.0


def format_metric(value: Optional[float], unit: str, decimals: int = 2) -> str:
    """Format a numeric sensor value with unit, or 'N/A' when unavailable."""
    val = _as_optional_float(value)
    if val is None:
        return "N/A"
    formatted = f"{val:.{decimals}f}"
    cleaned_unit = unit.strip()
    return f"{formatted} {cleaned_unit}" if cleaned_unit else formatted


def summarize_annotations(
    app_annotation: list[dict[str, Any]], annotated: bool
) -> dict[str, Any]:
    """Summarize mobile-app ground-truth annotations for UI pills and inspection."""
    raw_items = app_annotation if isinstance(app_annotation, list) else []
    labels: list[dict[str, Any]] = []
    has_empty_marker = False

    for entry in raw_items:
        if not isinstance(entry, Mapping):
            continue
        obj_name = _as_optional_str(entry.get("object_name")) or ""
        if obj_name.lower() == "empty_bucket":
            has_empty_marker = True
            continue
        waste_type = _as_optional_str(entry.get("waste_type"))
        coords = entry.get("xy_coord_list")
        coord_list = coords if isinstance(coords, list) else []
        labels.append(
            {
                "object_name": obj_name or "Unnamed item",
                "waste_type": waste_type,
                "xy_coord_list": coord_list,
            }
        )

    is_empty_bucket = has_empty_marker and len(labels) == 0

    if is_empty_bucket:
        summary_text = "Empty bucket"
    elif labels:
        rendered: list[str] = []
        for item in labels[:3]:
            if item["waste_type"]:
                rendered.append(f"{item['object_name']} ({item['waste_type']})")
            else:
                rendered.append(item["object_name"])
        summary_text = ", ".join(rendered)
        if len(labels) > 3:
            summary_text += f" +{len(labels) - 3} more"
    elif annotated:
        summary_text = "Annotated"
    else:
        summary_text = "Unannotated"

    return {
        "is_empty_bucket": is_empty_bucket,
        "labels": labels,
        "summary_text": summary_text,
    }


def compute_upload_delay_minutes(
    capture_utc: Optional[datetime], created_at: Optional[datetime]
) -> Optional[float]:
    """Compute non-negative delay in minutes between bin capture time and server ingestion."""
    if capture_utc is None or created_at is None:
        return None
    delta_minutes = (_as_utc(created_at) - _as_utc(capture_utc)).total_seconds() / 60.0
    return max(0.0, delta_minutes)


@dataclass
class BinSummary:
    device_id: str
    display_name: str
    name_source: str
    balena_uuid: Optional[str] = None
    is_online: Optional[bool] = None
    bme688_state: Optional[str] = None
    scan_count: int = 0
    latest_scan_at: Optional[datetime] = None
    first_scan_at: Optional[datetime] = None
    latest_color_image: Optional[str] = None
    latest_total_weight: Optional[float] = None

    @classmethod
    def from_api_dict(
        cls, data: Mapping[str, Any], legacy_aliases: Mapping[str, str]
    ) -> BinSummary:
        device_id = (
            _as_optional_str(data.get("deviceID"))
            or _as_optional_str(data.get("device_id"))
            or ""
        )
        raw_source = _as_optional_str(data.get("name_source")) or "device_id"
        raw_display = _as_optional_str(data.get("display_name"))

        # Strict OpenBalena-first precedence:
        # Legacy aliases are consulted ONLY when name_source == "device_id".
        if raw_source in _OPENBALENA_SOURCES and raw_display:
            display_name = raw_display
            name_source = raw_source
        elif raw_source == "device_id":
            alias = _as_optional_str(legacy_aliases.get(device_id))
            if alias:
                display_name = alias
                name_source = "legacy_alias"
            else:
                display_name = device_id
                name_source = "device_id"
        else:
            display_name = raw_display or device_id
            name_source = (
                raw_source if raw_source in _OPENBALENA_SOURCES else "device_id"
            )

        return cls(
            device_id=device_id,
            display_name=display_name,
            name_source=name_source,
            balena_uuid=_as_optional_str(data.get("balena_uuid")),
            is_online=_as_optional_bool(data.get("is_online")),
            bme688_state=_as_optional_str(data.get("bme688_state")),
            scan_count=max(0, _as_optional_int(data.get("scan_count"), default=0)),
            latest_scan_at=_parse_iso_datetime_utc(data.get("latest_scan_at")),
            first_scan_at=_parse_iso_datetime_utc(data.get("first_scan_at")),
            latest_color_image=_as_optional_str(data.get("latest_color_image")),
            latest_total_weight=_as_optional_float(data.get("latest_total_weight")),
        )

    def format_selector_label(self, now: Optional[datetime] = None) -> str:
        if self.name_source == "openbalena_live":
            if self.is_online is True:
                icon = "🟢"
            elif self.is_online is False:
                icon = "⚪"
            else:
                icon = "🔵"
        elif self.name_source == "openbalena_enrolled":
            icon = "🔵"
        elif self.name_source == "legacy_alias":
            icon = "🏷️"
        else:
            icon = "📦"

        count_label = "1 scan" if self.scan_count == 1 else f"{self.scan_count} scans"
        ref_dt = self.latest_scan_at or parse_capture_datetime_utc(
            self.latest_color_image
        )
        if ref_dt is not None:
            age_label = format_relative_age(ref_dt, now=now)
            return f"{icon} {self.display_name} · {count_label} · {age_label}"
        return f"{icon} {self.display_name} · {count_label}"


@dataclass
class ScanRecord:
    device_id: str
    color_image: str
    depth_image: Optional[str] = None
    heatmap_image: Optional[str] = None
    topology_map: Optional[str] = None
    voice_recording: Optional[str] = None
    weight_delta: Optional[float] = None
    total_weight: Optional[float] = None
    temperature: Optional[float] = None
    humidity: Optional[float] = None
    pressure: Optional[float] = None
    iaq: Optional[float] = None
    co2_eq: Optional[float] = None
    tvoc: Optional[float] = None
    transcription: str = ""
    has_custom_transcription: bool = False
    user_trigger: Optional[bool] = None
    created_at: Optional[datetime] = None
    last_modified: Optional[datetime] = None
    annotated: bool = False
    app_annotation: list[dict[str, Any]] = field(default_factory=list)
    commit_id: Optional[str] = None
    balena_uuid: Optional[str] = None
    capture_time_utc: Optional[datetime] = None
    raw: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_api_dict(cls, data: Mapping[str, Any]) -> ScanRecord:
        raw_dict = dict(data)
        color_image = _as_optional_str(data.get("colorImage")) or ""
        raw_transcription = data.get("transcription")
        transcription = (
            raw_transcription.strip() if isinstance(raw_transcription, str) else ""
        )

        raw_annotations = data.get("app_annotation")
        annotations: list[dict[str, Any]] = (
            [dict(item) for item in raw_annotations if isinstance(item, Mapping)]
            if isinstance(raw_annotations, list)
            else []
        )

        return cls(
            device_id=(
                _as_optional_str(data.get("deviceID"))
                or _as_optional_str(data.get("device_id"))
                or ""
            ),
            color_image=color_image,
            depth_image=_as_optional_str(data.get("depthImage")),
            heatmap_image=_as_optional_str(data.get("heatmapImage")),
            topology_map=_as_optional_str(data.get("topologyMap")),
            voice_recording=_as_optional_str(data.get("voiceRecording")),
            weight_delta=_as_optional_float(data.get("weight_delta")),
            total_weight=_as_optional_float(data.get("total_weight")),
            temperature=_as_optional_float(data.get("temperature")),
            humidity=_as_optional_float(data.get("humidity")),
            pressure=_as_optional_float(data.get("pressure")),
            iaq=_as_optional_float(data.get("iaq")),
            co2_eq=_as_optional_float(data.get("co2_eq")),
            tvoc=_as_optional_float(data.get("tvoc")),
            transcription=transcription,
            has_custom_transcription=bool(data.get("hasCustomTranscription", False)),
            user_trigger=_as_optional_bool(data.get("userTrigger")),
            created_at=_parse_iso_datetime_utc(data.get("createdAt")),
            last_modified=_parse_iso_datetime_utc(data.get("lastModified")),
            annotated=bool(data.get("annotated", False)) or len(annotations) > 0,
            app_annotation=annotations,
            commit_id=_as_optional_str(data.get("commitID")),
            balena_uuid=_as_optional_str(data.get("balena_uuid")),
            capture_time_utc=parse_capture_datetime_utc(color_image),
            raw=raw_dict,
        )


@dataclass
class ScanPage:
    items: list[ScanRecord]
    total: int
    page: int
    size: int
    pages: int
