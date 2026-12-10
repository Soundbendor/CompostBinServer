"""AppTest UI, integration, and security tests for the refactored Streamlit explorer."""

from datetime import datetime, timedelta, timezone
import io
from pathlib import Path
import sys
from typing import Any, Optional
import zipfile

from PIL import Image
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

STREAMLIT_DIR = Path(__file__).resolve().parent.parent
if str(STREAMLIT_DIR) not in sys.path:
    sys.path.append(str(STREAMLIT_DIR))

import api_driver as api_driver_module
import auth as auth_module
from models import BinSummary, ScanPage, ScanRecord
from views.overlays import (
    ENABLE_CV_SEGMENTATION,
    SegmentationMask,
    render_segmentation_overlay,
)


def _make_png_bytes(color: tuple[int, int, int] = (40, 150, 80)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (12, 12), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_ascii_ply_bytes() -> bytes:
    return (
        "ply\n"
        "format ascii 1.0\n"
        "element vertex 4\n"
        "property float x\n"
        "property float y\n"
        "property float z\n"
        "property uchar red\n"
        "property uchar green\n"
        "property uchar blue\n"
        "end_header\n"
        "0.10 0.20 0.50 200 100 50\n"
        "0.15 0.22 0.52 180 120 60\n"
        "0.20 0.25 0.55 150 140 70\n"
        "0.00 0.00 0.00 0 0 0\n"
    ).encode("utf-8")


def _make_zip_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("scan_metadata.json", '{"status": "ok"}')
    return buf.getvalue()


class FakeAPIDriver:
    """In-memory test double matching the v2 APIDriver contract."""

    def __init__(
        self,
        *,
        bins: list[BinSummary],
        scans_by_device: dict[str, list[ScanRecord]],
        media_map: dict[tuple[str, str], Optional[bytes]],
    ) -> None:
        self._bins = bins
        self._scans_by_device = scans_by_device
        self._media_map = media_map
        self.requested_media: list[tuple[str, str]] = []
        self.bundle_requests: list[tuple[str, str]] = []

    def get_fleet_summary(self) -> list[BinSummary]:
        return list(self._bins)

    def get_scan_page(
        self,
        device_id: str,
        page: int = 1,
        size: int = 50,
        after_date: str = "2023-01-01",
        after_time: str = "00:00:00",
    ) -> ScanPage:
        all_scans = list(self._scans_by_device.get(device_id, []))
        total = len(all_scans)
        if total == 0:
            return ScanPage(items=[], total=0, page=page, size=size, pages=0)
        pages = max(1, (total + size - 1) // size)
        start = (page - 1) * size
        end = start + size
        return ScanPage(
            items=all_scans[start:end],
            total=total,
            page=page,
            size=size,
            pages=pages,
        )

    def get_media_bytes(
        self,
        device_id: str,
        filename: str,
        max_bytes: int = api_driver_module.MAX_MEDIA_BYTES,
    ) -> Optional[bytes]:
        self.requested_media.append((device_id, filename))
        return self._media_map.get((device_id, filename))

    def build_scan_bundle_zip(self, device_id: str, scan: ScanRecord) -> bytes:
        self.bundle_requests.append((device_id, scan.color_image))
        return _make_zip_bytes()


def _sample_scan(
    device_id: str = "0000000000000001",
    color_image: str = "colorImage_2026-05-01--18-30-00.jpg",
    *,
    depth_image: Optional[str] = "depthImage_2026-05-01--18-30-00.jpg",
    heatmap_image: Optional[str] = "heatmapImage_2026-05-01--18-30-00.jpg",
    topology_map: Optional[str] = "topologyMap_2026-05-01--18-30-00.ply",
    voice_recording: Optional[str] = "voiceRecording_2026-05-01--18-30-00.wav",
    transcription: str = "Two banana peels and coffee grounds",
    has_custom_transcription: bool = False,
    user_trigger: Optional[bool] = True,
    weight_delta: Optional[float] = 145.5,
    total_weight: Optional[float] = 1850.0,
    capture_dt: Optional[datetime] = None,
    created_dt: Optional[datetime] = None,
    annotated: bool = True,
    app_annotation: Optional[list[dict[str, Any]]] = None,
) -> ScanRecord:
    cap = capture_dt or datetime(2026, 5, 1, 18, 30, 0, tzinfo=timezone.utc)
    cre = created_dt or (cap + timedelta(minutes=12))
    annotations = (
        app_annotation
        if app_annotation is not None
        else [
            {
                "object_name": "banana peel",
                "waste_type": "compost",
                "xy_coord_list": [[0.1, 0.1], [0.5, 0.5]],
            }
        ]
    )
    return ScanRecord(
        device_id=device_id,
        color_image=color_image,
        depth_image=depth_image,
        heatmap_image=heatmap_image,
        topology_map=topology_map,
        voice_recording=voice_recording,
        weight_delta=weight_delta,
        total_weight=total_weight,
        temperature=23.5,
        humidity=58.2,
        pressure=101.3,
        iaq=72.4,
        co2_eq=640.0,
        tvoc=0.85,
        transcription=transcription,
        has_custom_transcription=has_custom_transcription,
        user_trigger=user_trigger,
        created_at=cre,
        last_modified=cre,
        annotated=annotated,
        app_annotation=annotations,
        commit_id="abc1234",
        balena_uuid="11111111111111111111111111111111",
        capture_time_utc=cap,
        raw={
            "deviceID": device_id,
            "colorImage": color_image,
            "voiceRecording": voice_recording,
            "transcription": transcription,
        },
    )


@pytest.fixture(autouse=True)
def _clear_streamlit_caches():
    st.cache_data.clear()
    st.cache_resource.clear()
    yield
    st.cache_data.clear()
    st.cache_resource.clear()


def _run_authenticated_app(
    monkeypatch: pytest.MonkeyPatch,
    fake_api: FakeAPIDriver,
) -> AppTest:
    monkeypatch.setattr(
        auth_module,
        "require_authenticated_user",
        lambda: {"email": "researcher@oregonstate.edu", "name": "Test Researcher"},
    )
    monkeypatch.setattr(api_driver_module, "APIDriver", lambda *a, **kw: fake_api)
    at = AppTest.from_file(str(STREAMLIT_DIR / "streamlit.py"))
    at.run(timeout=15)
    return at


def test_authenticated_three_tab_render_lazy_ply_and_no_wav_fetch(monkeypatch):
    now = datetime.now(timezone.utc)
    scan_latest = _sample_scan(
        color_image="colorImage_2026-05-02--12-00-00.jpg",
        capture_dt=now - timedelta(hours=1),
        created_dt=now - timedelta(minutes=45),
    )
    scan_older = _sample_scan(
        color_image="colorImage_2026-05-01--12-00-00.jpg",
        transcription="Apple core",
        has_custom_transcription=True,
        user_trigger=False,
        weight_delta=42.0,
        total_weight=1704.5,
        capture_dt=now - timedelta(days=1),
        created_dt=now - timedelta(days=1),
    )
    openbalena_bin = BinSummary(
        device_id="0000000000000001",
        display_name="Kelley Engineering Lab",
        name_source="openbalena_live",
        balena_uuid="11111111111111111111111111111111",
        is_online=True,
        bme688_state="calibrated",
        scan_count=2,
        latest_scan_at=scan_latest.capture_time_utc,
        first_scan_at=scan_older.capture_time_utc,
        latest_color_image=scan_latest.color_image,
        latest_total_weight=1850.0,
    )
    legacy_bin = BinSummary(
        device_id="0000000000000002",
        display_name="Legacy Cafeteria Bin",
        name_source="legacy_alias",
        scan_count=5,
        latest_scan_at=now - timedelta(days=10),
        latest_total_weight=920.0,
    )

    png_bytes = _make_png_bytes()
    ply_bytes = _make_ascii_ply_bytes()
    fake_api = FakeAPIDriver(
        bins=[openbalena_bin, legacy_bin],
        scans_by_device={
            openbalena_bin.device_id: [scan_latest, scan_older],
            legacy_bin.device_id: [],
        },
        media_map={
            (openbalena_bin.device_id, scan_latest.color_image): png_bytes,
            (openbalena_bin.device_id, scan_latest.depth_image): png_bytes,
            (openbalena_bin.device_id, scan_latest.heatmap_image): png_bytes,
            (openbalena_bin.device_id, scan_latest.topology_map): ply_bytes,
            (openbalena_bin.device_id, scan_older.color_image): png_bytes,
        },
    )

    at = _run_authenticated_app(monkeypatch, fake_api)
    assert not at.exception

    # Top-level view switcher defaults to Scan Explorer
    assert at.session_state["active_view_tab"] == "Scan Explorer"

    # Sidebar shows OpenBalena provenance, online + BME688 status, serial, scan count
    sidebar_captions = [c.value for c in at.sidebar.caption]
    assert any("0000000000000001" in text for text in sidebar_captions)
    assert any("Source: OpenBalena" in text for text in sidebar_captions)
    assert any("Online" in text and "BME688: calibrated" in text for text in sidebar_captions)

    # Full sensor parity metrics rendered in Scan Explorer
    metric_labels = {m.label for m in at.metric}
    assert {
        "Item Weight (Δ)",
        "Total Bin Weight",
        "Temperature",
        "Humidity",
        "Pressure",
        "IAQ Index",
        "Equivalent CO₂",
        "bVOC-eq / tVOC",
    }.issubset(metric_labels)

    # Renamed view modes ("Grid View", "Depth") & navigation button order (Older -> Newer -> Newest)
    mode_radio = next(r for r in at.radio if r.key == "explorer_view_mode")
    assert mode_radio.options == [
        "Grid View",
        "RGB Color",
        "Depth",
        "Thermal IR",
        "3D Point Cloud (.ply)",
    ]
    nav_buttons = [
        b.label
        for b in at.button
        if b.key in ("nav_older_btn", "nav_newer_btn", "nav_latest_btn")
    ]
    assert nav_buttons == ["◀ Older", "Newer ▶", "Newest ⏭"]

    # Header omits Trigger:, UTC:, and Ingested: captions; .wav NEVER fetched
    all_markdown = [m.value for m in at.markdown]
    all_captions = [c.value for c in at.caption]
    assert any("Two banana peels and coffee grounds" in m for m in all_markdown)
    assert any("On-Device Whisper" in c for c in all_captions)
    assert not any("Trigger:" in c for c in all_captions)
    assert not any(c.startswith("UTC:") for c in all_captions)
    assert not any("Ingested:" in c for c in all_captions)
    assert not any(fname.endswith(".wav") for _, fname in fake_api.requested_media)

    # Lazy PLY: topology_map NOT fetched in default Grid View mode
    assert not any(fname.endswith(".ply") for _, fname in fake_api.requested_media)

    # Bundle ZIP NOT fetched until user clicks the button
    assert fake_api.bundle_requests == []

    # Switch to 3D Point Cloud (.ply) mode -> lazily fetches PLY and renders cleanly
    mode_radio.set_value("3D Point Cloud (.ply)").run(timeout=15)
    assert not at.exception
    assert any(fname.endswith(".ply") for _, fname in fake_api.requested_media)

    # Step to older scan and verify Edited in Mobile App provenance
    older_btn = next(b for b in at.button if b.key == "nav_older_btn")
    assert older_btn.disabled is False
    older_btn.click().run(timeout=15)
    assert not at.exception
    assert any("Apple core" in m.value for m in at.markdown)
    assert any("Edited in Mobile App" in c.value for c in at.caption)
    # Now at oldest boundary -> Older button disabled, Newer enabled
    older_btn_after = next(b for b in at.button if b.key == "nav_older_btn")
    newer_btn_after = next(b for b in at.button if b.key == "nav_newer_btn")
    assert older_btn_after.disabled is True
    assert newer_btn_after.disabled is False

    # Click Download Scan Bundle (.zip) -> generates bundle lazily on click
    bundle_btn = next(
        b for b in at.button if b.label == "Download Scan Bundle (.zip)"
    )
    bundle_btn.click().run(timeout=15)
    assert not at.exception
    assert fake_api.bundle_requests == [
        (openbalena_bin.device_id, scan_older.color_image)
    ]

    # Switch to Bin Trends view -> verify Scan Log has no "Trigger" column
    at.session_state["pending_active_view"] = "Bin Trends"
    at.run(timeout=15)
    assert not at.exception
    assert at.session_state["active_view_tab"] == "Bin Trends"
    assert len(at.dataframe) == 1
    assert "Trigger" not in list(at.dataframe[0].value.columns)

    # Switch to Fleet Overview view -> verify KPIs, no "Source" column, no Jump dropdown
    at.session_state["pending_active_view"] = "Fleet Overview"
    at.run(timeout=15)
    assert not at.exception
    assert at.session_state["active_view_tab"] == "Fleet Overview"
    fleet_metrics = {m.label for m in at.metric}
    assert {
        "Total Bins",
        "Active Last 7d",
        "Total Scans",
        "OpenBalena-Managed Bins",
    }.issubset(fleet_metrics)
    assert len(at.dataframe) == 1
    assert "Source" not in list(at.dataframe[0].value.columns)
    assert not any(s.key == "fleet_jump_bin_select" for s in at.selectbox)


def test_query_param_deep_link_and_fleet_jump_and_live_follow(monkeypatch):
    now = datetime.now(timezone.utc)
    scan_a1 = _sample_scan(
        device_id="0000000000000010",
        color_image="colorImage_2026-05-03--10-00-00.jpg",
        transcription="Latest coffee filter",
        capture_dt=now - timedelta(hours=1),
        created_dt=now - timedelta(hours=1),
    )
    scan_a2 = _sample_scan(
        device_id="0000000000000010",
        color_image="colorImage_2026-05-02--10-00-00.jpg",
        transcription="Pinned deep-link citrus peel",
        capture_dt=now - timedelta(days=1),
        created_dt=now - timedelta(days=1),
    )
    scan_b1 = _sample_scan(
        device_id="0000000000000020",
        color_image="colorImage_2026-05-01--08-00-00.jpg",
        transcription="Second bin lettuce leaves",
        capture_dt=now - timedelta(days=2),
        created_dt=now - timedelta(days=2),
    )
    bin_a = BinSummary(
        device_id="0000000000000010",
        display_name="Alpha Bin",
        name_source="openbalena_live",
        is_online=True,
        scan_count=2,
        latest_scan_at=scan_a1.capture_time_utc,
        latest_color_image=scan_a1.color_image,
        latest_total_weight=1200.0,
    )
    bin_b = BinSummary(
        device_id="0000000000000020",
        display_name="Beta Bin",
        name_source="device_id",
        scan_count=1,
        latest_scan_at=scan_b1.capture_time_utc,
        latest_color_image=scan_b1.color_image,
        latest_total_weight=650.0,
    )
    png_bytes = _make_png_bytes()
    fake_api = FakeAPIDriver(
        bins=[bin_a, bin_b],
        scans_by_device={
            bin_a.device_id: [scan_a1, scan_a2],
            bin_b.device_id: [scan_b1],
        },
        media_map={
            (bin_a.device_id, scan_a1.color_image): png_bytes,
            (bin_a.device_id, scan_a2.color_image): png_bytes,
            (bin_b.device_id, scan_b1.color_image): png_bytes,
        },
    )

    monkeypatch.setattr(
        auth_module,
        "require_authenticated_user",
        lambda: {"email": "researcher@oregonstate.edu", "name": "Test Researcher"},
    )
    monkeypatch.setattr(api_driver_module, "APIDriver", lambda *a, **kw: fake_api)

    def _qp_val(raw: Any) -> Any:
        return raw[0] if isinstance(raw, list) and len(raw) == 1 else raw

    # Deep link directly to bin_a + older scan_a2
    at = AppTest.from_file(str(STREAMLIT_DIR / "streamlit.py"))
    at.query_params["bin"] = bin_a.device_id
    at.query_params["scan"] = scan_a2.color_image
    at.run(timeout=15)
    assert not at.exception
    assert any("Pinned deep-link citrus peel" in m.value for m in at.markdown)
    assert _qp_val(at.query_params["bin"]) == bin_a.device_id
    assert _qp_val(at.query_params["scan"]) == scan_a2.color_image

    # Switch to Fleet Overview and simulate clicking row 1 (Beta Bin) -> jumps to Scan Explorer
    import views.fleet_overview as fleet_overview_module

    orig_dataframe = fleet_overview_module.st.dataframe
    click_triggered = {"done": False}

    def _selecting_dataframe(*args: Any, **kwargs: Any) -> Any:
        result = orig_dataframe(*args, **kwargs)
        if not click_triggered["done"] and str(kwargs.get("key", "")).startswith(
            "fleet_overview_table_"
        ):
            click_triggered["done"] = True
            return {"selection": {"rows": [1], "columns": []}}
        return result

    monkeypatch.setattr(fleet_overview_module.st, "dataframe", _selecting_dataframe)
    at.session_state["pending_active_view"] = "Fleet Overview"
    at.run(timeout=15)
    assert not at.exception
    assert at.session_state["active_view_tab"] == "Scan Explorer"
    assert any("Second bin lettuce leaves" in m.value for m in at.markdown)
    assert any("Source: Unaliased" in c.value for c in at.sidebar.caption)
    assert _qp_val(at.query_params["bin"]) == bin_b.device_id

    # Toggle Live Demo Follow (10s) on and verify fragment renders without error
    live_toggle = next(t for t in at.sidebar.toggle if t.key == "sidebar_live_follow")
    live_toggle.set_value(True).run(timeout=15)
    assert not at.exception
    assert any("Second bin lettuce leaves" in m.value for m in at.markdown)


def test_legacy_alias_sidebar_and_missing_404_modalities_render_gracefully(monkeypatch):
    now = datetime.now(timezone.utc)
    scan_partial = _sample_scan(
        device_id="0000000000000099",
        color_image="colorImage_2026-04-10--09-15-00.jpg",
        depth_image="depthImage_2026-04-10--09-15-00.jpg",
        heatmap_image="heatmapImage_2026-04-10--09-15-00.jpg",
        topology_map=None,
        transcription="",
        user_trigger=None,
        capture_dt=now - timedelta(hours=3),
        created_dt=now - timedelta(hours=3),
        annotated=False,
        app_annotation=[],
    )
    legacy_bin = BinSummary(
        device_id="0000000000000099",
        display_name="Legacy Kitchen Bin",
        name_source="legacy_alias",
        scan_count=1,
        latest_scan_at=scan_partial.capture_time_utc,
        latest_color_image=scan_partial.color_image,
        latest_total_weight=420.0,
    )
    fake_api = FakeAPIDriver(
        bins=[legacy_bin],
        scans_by_device={legacy_bin.device_id: [scan_partial]},
        media_map={
            (legacy_bin.device_id, scan_partial.color_image): _make_png_bytes(),
            # Simulate 404 (None) for both depth and heatmap
            (legacy_bin.device_id, scan_partial.depth_image): None,
            (legacy_bin.device_id, scan_partial.heatmap_image): None,
        },
    )

    at = _run_authenticated_app(monkeypatch, fake_api)
    assert not at.exception

    sidebar_captions = [c.value for c in at.sidebar.caption]
    assert any("Source: Legacy Alias" in text for text in sidebar_captions)

    # Graceful 404 cards for missing depth & heatmap
    info_messages = [box.value for box in at.info]
    assert info_messages.count("Not captured for this scan") >= 2
    assert any("No voice transcription captured" in c.value for c in at.caption)

    # Omitted userTrigger (None) is treated as Lid-Triggered (included in Lid-Triggered filter)
    trigger_select = next(
        s for s in at.selectbox if s.key == "explorer_trigger_filter"
    )
    trigger_select.set_value("Lid-Triggered").run(timeout=15)
    assert not at.exception
    assert any("Lid-Triggered" in m.value for m in at.markdown)
    assert not any("No lid-triggered scans found" in box.value for box in at.info)


def test_omitted_user_trigger_defaults_to_lid_triggered_labels():
    from views.scan_explorer import (
        _format_quick_jump_label,
        _trigger_badge_text,
        _trigger_short_tag,
    )

    assert _trigger_badge_text(None) == "Lid-Triggered Drop"
    assert _trigger_badge_text(True) == "Lid-Triggered Drop"
    assert _trigger_badge_text(False) == "Scheduled Scan"

    assert _trigger_short_tag(None) == "Lid"
    assert _trigger_short_tag(True) == "Lid"
    assert _trigger_short_tag(False) == "Sched"

    now = datetime.now(timezone.utc)
    omitted_scan = _sample_scan(
        device_id="0000000000000099",
        color_image="colorImage_2026-04-10--09-15-00.jpg",
        depth_image=None,
        heatmap_image=None,
        topology_map=None,
        transcription="apple peel",
        user_trigger=None,
        capture_dt=now,
        created_dt=now,
        annotated=False,
        app_annotation=[],
    )
    assert "[Lid]" in _format_quick_jump_label(omitted_scan, "UTC")


def test_empty_fleet_and_empty_bin_render_without_exception(monkeypatch):
    # Case 1: zero bins in fleet
    empty_fleet_api = FakeAPIDriver(bins=[], scans_by_device={}, media_map={})
    at_empty = _run_authenticated_app(monkeypatch, empty_fleet_api)
    assert not at_empty.exception
    assert any("No bins" in box.value for box in at_empty.info)

    # Case 2: enrolled bin with zero scans
    st.cache_data.clear()
    st.cache_resource.clear()
    empty_bin = BinSummary(
        device_id="0000000000000007",
        display_name="Freshly Enrolled Bin",
        name_source="openbalena_enrolled",
        scan_count=0,
    )
    zero_scans_api = FakeAPIDriver(
        bins=[empty_bin],
        scans_by_device={empty_bin.device_id: []},
        media_map={},
    )
    at_zero = _run_authenticated_app(monkeypatch, zero_scans_api)
    assert not at_zero.exception
    assert any(
        "Source: OpenBalena (cached)" in c.value for c in at_zero.sidebar.caption
    )
    assert any("No scans" in box.value for box in at_zero.info)


def test_security_invariants_no_unsafe_html_and_no_audio_player():
    files_to_check = [STREAMLIT_DIR / "streamlit.py"] + sorted(
        (STREAMLIT_DIR / "views").glob("*.py")
    )
    assert len(files_to_check) >= 7
    for path in files_to_check:
        source = path.read_text(encoding="utf-8")
        assert "unsafe_allow_html" not in source, f"Forbidden HTML flag in {path.name}"
        assert "st.audio" not in source, f"Forbidden audio player in {path.name}"


def test_shelved_segmentation_overlay_is_noop():
    assert ENABLE_CV_SEGMENTATION is False
    raw = b"canonical-rgb-bytes"
    mask = SegmentationMask(
        label="apple_core",
        waste_type="compost",
        confidence=0.92,
        polygon=[(0.1, 0.1), (0.4, 0.4)],
    )
    assert render_segmentation_overlay(raw, [mask]) == raw
    assert render_segmentation_overlay(raw, [mask], enabled=True) == raw


def test_trend_charts_use_transparent_legends_for_dark_and_light_theme_contrast():
    from views.trends import (
        _build_climate_chart,
        _build_gas_chart,
        _build_trends_dataframe,
        _build_weight_chart,
    )

    now = datetime.now(timezone.utc)
    df = _build_trends_dataframe(
        [_sample_scan(capture_dt=now - timedelta(hours=1), created_dt=now)],
        "America/Los_Angeles",
    )
    for builder in (_build_weight_chart, _build_climate_chart, _build_gas_chart):
        fig = builder(df)
        assert fig.layout.legend.bgcolor == "rgba(0,0,0,0)"
        assert fig.layout.paper_bgcolor == "rgba(0,0,0,0)"
        assert fig.layout.plot_bgcolor == "rgba(0,0,0,0)"

    assert _build_climate_chart(df).layout.title.text == "Bin Temperature Over Time"
    assert _build_gas_chart(df).layout.title.text == "Air Quality Over Time"
    assert (STREAMLIT_DIR / "assets" / "soundbendor_logo_darkBG.png").is_file()
    config_text = (STREAMLIT_DIR / ".streamlit" / "config.toml").read_text(encoding="utf-8")
    assert 'base = "dark"' in config_text
