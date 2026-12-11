from datetime import datetime, timezone
from pathlib import Path
import struct
import sys

import numpy as np
import pytest

STREAMLIT_DIR = Path(__file__).resolve().parent.parent
if str(STREAMLIT_DIR) not in sys.path:
    sys.path.append(str(STREAMLIT_DIR))

from models import (
    BinSummary,
    ScanPage,
    ScanRecord,
    celsius_to_fahrenheit,
    classify_iaq,
    compute_upload_delay_minutes,
    format_metric,
    format_relative_age,
    format_timestamp,
    parse_capture_datetime_utc,
    summarize_annotations,
)
from ply_parser import PLYParseError, PointCloudData, parse_ply_bytes


def _make_binary_ply(
    header_lines: list[str],
    payload: bytes,
) -> bytes:
    header = "\n".join(header_lines + ["end_header"]) + "\n"
    return header.encode("ascii") + payload


def test_bin_summary_strict_openbalena_first_precedence():
    legacy_aliases = {
        "dev-live": "Legacy Should Not Override Live",
        "dev-enrolled": "Legacy Should Not Override Enrolled",
        "dev-retired": "Retired Lab Bin",
    }

    live = BinSummary.from_api_dict(
        {
            "deviceID": "dev-live",
            "display_name": "kitchen-bin-01",
            "name_source": "openbalena_live",
            "balena_uuid": "a1b2c3d4",
            "is_online": True,
            "bme688_state": "CALIBRATED",
            "scan_count": 42,
            "latest_scan_at": "2026-06-01T18:00:00Z",
            "first_scan_at": "2026-05-01T10:00:00Z",
            "latest_color_image": "colorImage_2026-06-01--18-00-00.jpg",
            "latest_total_weight": 1234.5,
        },
        legacy_aliases,
    )
    assert live.display_name == "kitchen-bin-01"
    assert live.name_source == "openbalena_live"
    assert live.is_online is True
    assert live.bme688_state == "CALIBRATED"
    assert live.scan_count == 42
    assert live.latest_total_weight == pytest.approx(1234.5)
    assert live.latest_scan_at == datetime(2026, 6, 1, 18, 0, 0, tzinfo=timezone.utc)

    enrolled = BinSummary.from_api_dict(
        {
            "deviceID": "dev-enrolled",
            "display_name": "patio-bin-02",
            "name_source": "openbalena_enrolled",
            "balena_uuid": "deadbeef",
            "scan_count": 7,
        },
        legacy_aliases,
    )
    assert enrolled.display_name == "patio-bin-02"
    assert enrolled.name_source == "openbalena_enrolled"

    retired = BinSummary.from_api_dict(
        {
            "deviceID": "dev-retired",
            "display_name": None,
            "name_source": "device_id",
            "scan_count": 12,
        },
        legacy_aliases,
    )
    assert retired.display_name == "Retired Lab Bin"
    assert retired.name_source == "legacy_alias"

    unaliased = BinSummary.from_api_dict(
        {
            "deviceID": "dev-unknown",
            "display_name": None,
            "name_source": "device_id",
            "scan_count": 1,
        },
        legacy_aliases,
    )
    assert unaliased.display_name == "dev-unknown"
    assert unaliased.name_source == "device_id"


def test_bin_summary_format_selector_label():
    now = datetime(2026, 6, 1, 18, 30, 0, tzinfo=timezone.utc)

    online_bin = BinSummary(
        device_id="001",
        display_name="kitchen-bin-01",
        name_source="openbalena_live",
        is_online=True,
        scan_count=1,
        latest_scan_at=datetime(2026, 6, 1, 18, 0, 0, tzinfo=timezone.utc),
    )
    assert online_bin.format_selector_label(now=now) == "🟢 kitchen-bin-01 · 1 scan · 30m ago"

    offline_bin = BinSummary(
        device_id="002",
        display_name="garage-bin",
        name_source="openbalena_live",
        is_online=False,
        scan_count=5,
        latest_scan_at=datetime(2026, 5, 30, 18, 30, 0, tzinfo=timezone.utc),
    )
    assert offline_bin.format_selector_label(now=now) == "⚪ garage-bin · 5 scans · 2d ago"

    legacy_bin = BinSummary(
        device_id="003",
        display_name="Old Prototype",
        name_source="legacy_alias",
        scan_count=0,
    )
    assert legacy_bin.format_selector_label(now=now) == "🏷️ Old Prototype · 0 scans"


def test_scan_record_from_api_dict_full_and_malformed():
    full = ScanRecord.from_api_dict(
        {
            "deviceID": "0000000012345678",
            "colorImage": "colorImage_2026-04-15--12-34-56.jpg",
            "depthImage": "depthImage_2026-04-15--12-34-56.png",
            "heatmapImage": "heatmapImage_2026-04-15--12-34-56.png",
            "topologyMap": "topologyMap_2026-04-15--12-34-56.ply",
            "voiceRecording": "voiceRecording_2026-04-15--12-34-56.wav",
            "weight_delta": 145.2,
            "total_weight": 2145.8,
            "temperature": 21.5,
            "humidity": 54.0,
            "pressure": 101.32,
            "iaq": 65.4,
            "co2_eq": 512.0,
            "tvoc": 0.42,
            "transcription": "  coffee grounds and banana peel  ",
            "hasCustomTranscription": True,
            "userTrigger": True,
            "createdAt": "2026-04-15T12:45:00Z",
            "lastModified": "2026-04-15T13:00:00",
            "annotated": False,
            "app_annotation": [
                {"object_name": "banana peel", "waste_type": "compost", "xy_coord_list": [[0, 0], [1, 1]]}
            ],
            "commitID": "abc1234",
            "balena_uuid": "uuid-9999",
        }
    )
    assert full.device_id == "0000000012345678"
    assert full.color_image == "colorImage_2026-04-15--12-34-56.jpg"
    assert full.depth_image == "depthImage_2026-04-15--12-34-56.png"
    assert full.heatmap_image == "heatmapImage_2026-04-15--12-34-56.png"
    assert full.topology_map == "topologyMap_2026-04-15--12-34-56.ply"
    assert not hasattr(full, "voice_recording")
    assert "voiceRecording" not in full.raw
    assert full.transcription == "coffee grounds and banana peel"
    assert full.has_custom_transcription is True
    assert full.user_trigger is True
    assert full.annotated is True
    assert len(full.app_annotation) == 1
    assert full.balena_uuid == "uuid-9999"
    assert full.commit_id == "abc1234"
    assert full.capture_time_utc == datetime(2026, 4, 15, 12, 34, 56, tzinfo=timezone.utc)
    assert full.created_at == datetime(2026, 4, 15, 12, 45, 0, tzinfo=timezone.utc)
    assert full.last_modified == datetime(2026, 4, 15, 13, 0, 0, tzinfo=timezone.utc)
    assert full.raw["deviceID"] == "0000000012345678"

    malformed = ScanRecord.from_api_dict(
        {
            "deviceID": "001",
            "colorImage": "legacy_no_ts.jpg",
            "weight_delta": "not-a-float",
            "total_weight": float("nan"),
            "temperature": float("inf"),
            "humidity": True,
            "pressure": None,
            "iaq": "75.5",
            "userTrigger": "yes",
            "createdAt": "not-a-date",
            "app_annotation": "invalid",
        }
    )
    assert malformed.weight_delta is None
    assert malformed.total_weight is None
    assert malformed.temperature is None
    assert malformed.humidity is None
    assert malformed.pressure is None
    assert malformed.iaq == pytest.approx(75.5)
    assert malformed.user_trigger is None
    assert malformed.created_at is None
    assert malformed.capture_time_utc is None
    assert malformed.app_annotation == []
    assert malformed.annotated is False


def test_pure_helper_functions():
    dt = parse_capture_datetime_utc("/data/001/colorImage_2026-01-15--20-00-00.jpg")
    assert dt == datetime(2026, 1, 15, 20, 0, 0, tzinfo=timezone.utc)
    assert parse_capture_datetime_utc("bad.jpg") is None
    assert parse_capture_datetime_utc(None) is None

    assert format_timestamp(dt, "America/Los_Angeles") == "2026-01-15 12:00:00 PST"
    assert format_timestamp(dt, "UTC") == "2026-01-15 20:00:00 UTC"
    assert format_timestamp(dt, "Invalid/Zone") == "2026-01-15 20:00:00 UTC"
    assert format_timestamp(None) == "Unknown"

    now = datetime(2026, 1, 15, 20, 0, 30, tzinfo=timezone.utc)
    assert format_relative_age(dt, now=now) == "just now"
    assert format_relative_age(datetime(2026, 1, 15, 19, 45, 0, tzinfo=timezone.utc), now=now) == "15m ago"
    assert format_relative_age(datetime(2026, 1, 15, 17, 0, 0, tzinfo=timezone.utc), now=now) == "3h ago"
    assert format_relative_age(datetime(2026, 1, 10, 20, 0, 0, tzinfo=timezone.utc), now=now) == "5d ago"
    assert format_relative_age(datetime(2025, 10, 15, 20, 0, 0, tzinfo=timezone.utc), now=now) == "3mo ago"
    assert format_relative_age(datetime(2024, 1, 15, 20, 0, 0, tzinfo=timezone.utc), now=now) == "2y ago"
    assert format_relative_age(None, now=now) == "Unknown"

    assert classify_iaq(None) == ("Unknown", "gray")
    assert classify_iaq(-5.0) == ("Unknown", "gray")
    assert classify_iaq(25.0) == ("Excellent", "green")
    assert classify_iaq(85.0) == ("Good", "green")
    assert classify_iaq(125.0) == ("Lightly Polluted", "orange")
    assert classify_iaq(180.0) == ("Moderately Polluted", "orange")
    assert classify_iaq(225.0) == ("Heavily Polluted", "red")
    assert classify_iaq(310.0) == ("Severely Polluted", "red")
    assert classify_iaq(420.0) == ("Extremely Polluted", "violet")

    assert celsius_to_fahrenheit(0.0) == pytest.approx(32.0)
    assert celsius_to_fahrenheit(100.0) == pytest.approx(212.0)
    assert celsius_to_fahrenheit(None) is None
    assert celsius_to_fahrenheit(float("nan")) is None

    assert format_metric(22.456, "°C", decimals=1) == "22.5 °C"
    assert format_metric(101.32, "kPa") == "101.32 kPa"
    assert format_metric(42.0, "", decimals=0) == "42"
    assert format_metric(None, "g") == "N/A"
    assert format_metric(float("inf"), "g") == "N/A"

    empty_summary = summarize_annotations(
        [{"object_name": "empty_bucket", "waste_type": "", "xy_coord_list": []}],
        annotated=True,
    )
    assert empty_summary["is_empty_bucket"] is True
    assert empty_summary["labels"] == []
    assert "Empty" in empty_summary["summary_text"]

    labeled_summary = summarize_annotations(
        [
            {"object_name": "apple core", "waste_type": "compost", "xy_coord_list": [[1, 2]]},
            {"object_name": "wrapper", "waste_type": "landfill", "xy_coord_list": []},
            {"object_name": "napkin", "waste_type": "compost", "xy_coord_list": []},
            {"object_name": "fork", "waste_type": "recycling", "xy_coord_list": []},
        ],
        annotated=True,
    )
    assert labeled_summary["is_empty_bucket"] is False
    assert len(labeled_summary["labels"]) == 4
    assert "+1 more" in labeled_summary["summary_text"]
    assert "apple core (compost)" in labeled_summary["summary_text"]

    unannotated_summary = summarize_annotations([], annotated=False)
    assert unannotated_summary["is_empty_bucket"] is False
    assert unannotated_summary["summary_text"] == "Unannotated"

    delay = compute_upload_delay_minutes(
        datetime(2026, 1, 15, 20, 0, 0, tzinfo=timezone.utc),
        datetime(2026, 1, 15, 20, 12, 30, tzinfo=timezone.utc),
    )
    assert delay == pytest.approx(12.5)
    # Slight negative clock skew clamps cleanly to 0.0
    assert (
        compute_upload_delay_minutes(
            datetime(2026, 1, 15, 20, 0, 5, tzinfo=timezone.utc),
            datetime(2026, 1, 15, 20, 0, 0, tzinfo=timezone.utc),
        )
        == 0.0
    )
    assert compute_upload_delay_minutes(None, dt) is None


def test_parse_ply_binary_realsense_format_with_faces_and_filtering():
    # Matches pyrealsense2 export_to_ply layout: float x,y,z + uchar red,green,blue + trailing faces
    vertex_records = [
        (0.1, 0.2, 0.5, 255, 10, 20),  # valid
        (0.0, 0.0, 0.0, 0, 0, 0),  # filtered: zero-depth origin
        (0.3, 0.4, 0.0, 12, 34, 56),  # filtered: z == 0
        (float("nan"), 0.2, 0.5, 1, 2, 3),  # filtered: non-finite
        (0.5, -0.2, 0.8, 100, 150, 200),  # valid
        (float("inf"), 0.0, 1.0, 5, 6, 7),  # filtered: non-finite
    ]
    payload = b"".join(struct.pack("<fffBBB", *row) for row in vertex_records)
    # Append a dummy binary face record after vertices to ensure it is safely ignored
    payload += struct.pack("<Biii", 3, 0, 1, 2)

    ply_bytes = _make_binary_ply(
        [
            "ply",
            "format binary_little_endian 1.0",
            "comment pyrealsense2 generated",
            f"element vertex {len(vertex_records)}",
            "property float x",
            "property float y",
            "property float z",
            "property uchar red",
            "property uchar green",
            "property uchar blue",
            "element face 1",
            "property list uchar int vertex_indices",
        ],
        payload,
    )

    cloud = parse_ply_bytes(ply_bytes)
    assert isinstance(cloud, PointCloudData)
    assert cloud.total_vertices == 6
    assert cloud.valid_vertices == 2
    assert cloud.displayed_vertices == 2
    np.testing.assert_allclose(cloud.x, [0.1, 0.5], rtol=1e-5)
    np.testing.assert_allclose(cloud.y, [0.2, -0.2], rtol=1e-5)
    np.testing.assert_allclose(cloud.z, [0.5, 0.8], rtol=1e-5)
    assert cloud.rgb is not None
    assert cloud.rgb.dtype == np.uint8
    np.testing.assert_array_equal(cloud.rgb, [[255, 10, 20], [100, 150, 200]])


def test_parse_ply_binary_double_diffuse_rgb_extra_props_and_striding():
    count = 100
    rows = []
    for i in range(count):
        rows.append(
            struct.pack(
                "<dddfffBBBB",
                float(i) * 0.01,
                float(i) * -0.01,
                0.5 + float(i) * 0.002,
                0.0,
                0.0,
                1.0,  # nx, ny, nz extra properties
                i % 256,
                (i * 2) % 256,
                (i * 3) % 256,
                255,  # alpha extra property
            )
        )
    ply_bytes = _make_binary_ply(
        [
            "ply",
            "format binary_little_endian 1.0",
            f"element vertex {count}",
            "property double x",
            "property double y",
            "property double z",
            "property float32 nx",
            "property float32 ny",
            "property float32 nz",
            "property uint8 diffuse_red",
            "property uint8 diffuse_green",
            "property uint8 diffuse_blue",
            "property uchar alpha",
        ],
        b"".join(rows),
    )

    cloud = parse_ply_bytes(ply_bytes, max_points=25)
    assert cloud.total_vertices == 100
    assert cloud.valid_vertices == 100
    assert cloud.displayed_vertices <= 25
    assert cloud.displayed_vertices == 25
    assert cloud.rgb is not None
    assert cloud.rgb.shape == (25, 3)


def test_parse_ply_ascii_with_and_without_rgb():
    ascii_with_rgb = (
        "ply\n"
        "format ascii 1.0\n"
        "element vertex 4\n"
        "property float x\n"
        "property float y\n"
        "property float z\n"
        "property float confidence\n"
        "property uchar red\n"
        "property uchar green\n"
        "property uchar blue\n"
        "end_header\n"
        "0.1 0.2 0.3 0.99 10 20 30\n"
        "0.0 0.0 0.0 0.00 0 0 0\n"
        "0.4 0.5 0.6 0.85 40 50 60\n"
        "nan 0.1 0.2 0.50 70 80 90\n"
    ).encode("ascii")

    cloud = parse_ply_bytes(ascii_with_rgb)
    assert cloud.total_vertices == 4
    assert cloud.valid_vertices == 2
    assert cloud.displayed_vertices == 2
    assert cloud.rgb is not None
    np.testing.assert_array_equal(cloud.rgb, [[10, 20, 30], [40, 50, 60]])

    ascii_no_rgb = (
        "ply\r\n"
        "format ascii 1.0\r\n"
        "element vertex 2\r\n"
        "property float x\r\n"
        "property float y\r\n"
        "property float z\r\n"
        "end_header\r\n"
        "1.0 2.0 3.0\r\n"
        "4.0 5.0 6.0\r\n"
    ).encode("ascii")

    cloud_no_rgb = parse_ply_bytes(ascii_no_rgb)
    assert cloud_no_rgb.rgb is None
    assert cloud_no_rgb.displayed_vertices == 2


def test_parse_ply_zero_vertices_and_error_conditions():
    empty_ply = (
        "ply\n"
        "format binary_little_endian 1.0\n"
        "element vertex 0\n"
        "property float x\n"
        "property float y\n"
        "property float z\n"
        "end_header\n"
    ).encode("ascii")
    cloud = parse_ply_bytes(empty_ply)
    assert cloud.total_vertices == 0
    assert cloud.valid_vertices == 0
    assert cloud.displayed_vertices == 0
    assert cloud.x.size == 0

    with pytest.raises(PLYParseError, match="Empty"):
        parse_ply_bytes(b"")

    with pytest.raises(PLYParseError, match="maximum allowed size"):
        parse_ply_bytes(empty_ply, max_bytes=10)

    with pytest.raises(PLYParseError, match="positive"):
        parse_ply_bytes(empty_ply, max_points=0)

    with pytest.raises(PLYParseError, match="magic"):
        parse_ply_bytes(b"not-a-ply\nend_header\n")

    with pytest.raises(PLYParseError, match="end_header"):
        parse_ply_bytes(b"ply\nformat ascii 1.0\n")

    with pytest.raises(PLYParseError, match="Unsupported PLY format"):
        parse_ply_bytes(b"ply\nformat binary_big_endian 1.0\nend_header\n")

    with pytest.raises(PLYParseError, match="vertex"):
        parse_ply_bytes(b"ply\nformat ascii 1.0\nelement face 0\nend_header\n")

    with pytest.raises(PLYParseError, match="x, y, and z"):
        parse_ply_bytes(
            b"ply\nformat ascii 1.0\nelement vertex 1\nproperty float x\nproperty float y\nend_header\n1.0 2.0\n"
        )

    with pytest.raises(PLYParseError, match="Truncated binary"):
        parse_ply_bytes(
            b"ply\nformat binary_little_endian 1.0\nelement vertex 5\nproperty float x\nproperty float y\nproperty float z\nend_header\n1234"
        )

    with pytest.raises(PLYParseError, match="Truncated ASCII"):
        parse_ply_bytes(
            b"ply\nformat ascii 1.0\nelement vertex 2\nproperty float x\nproperty float y\nproperty float z\nend_header\n1.0 2.0 3.0\n"
        )

    with pytest.raises(PLYParseError, match="Malformed numeric"):
        parse_ply_bytes(
            b"ply\nformat ascii 1.0\nelement vertex 1\nproperty float x\nproperty float y\nproperty float z\nend_header\n1.0 oops 3.0\n"
        )
