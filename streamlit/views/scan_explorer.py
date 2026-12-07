"""Tab 1 — Multimodal Scan Explorer with lazy 3D point clouds and full sensor parity."""

from collections.abc import Callable
from datetime import date
from typing import Any, Optional

import plotly.graph_objects as go
import streamlit as st

from api_driver import APIDriverError
from models import (
    BinSummary,
    ScanPage,
    ScanRecord,
    celsius_to_fahrenheit,
    classify_iaq,
    compute_upload_delay_minutes,
    format_metric,
    format_timestamp,
    summarize_annotations,
)
from ply_parser import PLYParseError, PointCloudData, parse_ply_bytes
from views.overlays import render_segmentation_overlay

EXPLORER_PAGE_SIZE = 50
TRIGGER_OPTIONS = ("All Scans", "Lid-Triggered", "Scheduled")
VIEW_MODES = (
    "3-Up Demo Grid",
    "RGB Color",
    "Aligned Depth",
    "Thermal IR",
    "3D Point Cloud (.ply)",
)

_MISSING_MEDIA_MESSAGE = "Not captured for this scan"


def _trigger_badge_text(user_trigger: Optional[bool]) -> str:
    if user_trigger is True:
        return "Lid-Triggered Drop"
    if user_trigger is False:
        return "Scheduled Scan"
    return "Legacy Scan"


def _trigger_short_tag(user_trigger: Optional[bool]) -> str:
    if user_trigger is True:
        return "Lid"
    if user_trigger is False:
        return "Sched"
    return "Legacy"


def _format_quick_jump_label(scan: ScanRecord, tz_name: str) -> str:
    ts = format_timestamp(scan.capture_time_utc or scan.created_at, tz_name)
    trigger = _trigger_short_tag(scan.user_trigger)
    delta_str = (
        f"{scan.weight_delta:+.1f} g"
        if scan.weight_delta is not None
        else "Δ N/A"
    )
    parts = [ts, f"[{trigger}]", delta_str]
    snippet = scan.transcription.strip()
    if snippet:
        short = snippet if len(snippet) <= 36 else f"{snippet[:33]}..."
        parts.append(f'"{short}"')
    return " · ".join(parts)


def _format_delay_badge(delay_minutes: float) -> str:
    if delay_minutes >= 60.0:
        hours = delay_minutes / 60.0
        return f"Offline upload delay: +{hours:.1f} hr"
    return f"Offline upload delay: +{delay_minutes:.0f} min"


def _safe_fetch_media(
    fetch_media_bytes: Callable[[str, str], Optional[bytes]],
    device_id: str,
    filename: Optional[str],
) -> tuple[Optional[bytes], Optional[str]]:
    """Fetch media bytes returning ``(bytes_or_none, error_message_or_none)``."""
    if not filename or not filename.strip():
        return None, None
    try:
        return fetch_media_bytes(device_id, filename.strip()), None
    except APIDriverError:
        return None, "Unable to retrieve media from the API."


def _build_point_cloud_figure(cloud: PointCloudData) -> go.Figure:
    marker_kwargs: dict[str, Any] = {"size": 2, "opacity": 0.92}
    if cloud.rgb is not None and len(cloud.rgb) == len(cloud.x):
        marker_kwargs["color"] = [
            f"rgb({int(r)},{int(g)},{int(b)})"
            for r, g, b in cloud.rgb
        ]
    else:
        marker_kwargs["color"] = cloud.z
        marker_kwargs["colorscale"] = "Viridis"

    fig = go.Figure(
        data=[
            go.Scatter3d(
                x=cloud.x,
                y=cloud.y,
                z=cloud.z,
                mode="markers",
                marker=marker_kwargs,
                hovertemplate=(
                    "X: %{x:.3f} m<br>Y: %{y:.3f} m<br>Z: %{z:.3f} m<extra></extra>"
                ),
            )
        ]
    )
    fig.update_layout(
        scene=dict(
            xaxis_title="X (m)",
            yaxis_title="Y (m)",
            zaxis_title="Z (m)",
            aspectmode="data",
        ),
        margin=dict(l=0, r=0, t=10, b=0),
        height=520,
    )
    return fig


def _render_image_card(
    title: str,
    hardware_caption: str,
    media_bytes: Optional[bytes],
    error_message: Optional[str],
    *,
    apply_overlay: bool = False,
) -> None:
    with st.container(border=True):
        st.markdown(f"**{title}**")
        if error_message:
            st.warning(error_message)
        elif media_bytes:
            rendered = (
                render_segmentation_overlay(media_bytes)
                if apply_overlay
                else media_bytes
            )
            st.image(rendered, caption=hardware_caption, width="stretch")
        else:
            st.info(_MISSING_MEDIA_MESSAGE)


def _render_visual_column(
    device_id: str,
    scan: ScanRecord,
    fetch_media_bytes: Callable[[str, str], Optional[bytes]],
) -> None:
    view_mode = st.radio(
        "Visual Modality",
        options=list(VIEW_MODES),
        horizontal=True,
        label_visibility="collapsed",
        key="explorer_view_mode",
    )

    if view_mode == "3-Up Demo Grid":
        rgb_bytes, rgb_err = _safe_fetch_media(
            fetch_media_bytes, device_id, scan.color_image
        )
        depth_bytes, depth_err = _safe_fetch_media(
            fetch_media_bytes, device_id, scan.depth_image
        )
        heat_bytes, heat_err = _safe_fetch_media(
            fetch_media_bytes, device_id, scan.heatmap_image
        )
        c1, c2, c3 = st.columns(3, gap="small")
        with c1:
            _render_image_card(
                "RGB Color",
                "RealSense D405/D401 RGB",
                rgb_bytes,
                rgb_err,
                apply_overlay=True,
            )
        with c2:
            _render_image_card(
                "Aligned Depth",
                "Aligned Depth Jet Colormap",
                depth_bytes,
                depth_err,
            )
        with c3:
            _render_image_card(
                "Thermal IR",
                "MLX90640 Thermal IR",
                heat_bytes,
                heat_err,
            )
        return

    if view_mode == "RGB Color":
        rgb_bytes, rgb_err = _safe_fetch_media(
            fetch_media_bytes, device_id, scan.color_image
        )
        _render_image_card(
            "RGB Color",
            "RealSense D405/D401 RGB",
            rgb_bytes,
            rgb_err,
            apply_overlay=True,
        )
        return

    if view_mode == "Aligned Depth":
        depth_bytes, depth_err = _safe_fetch_media(
            fetch_media_bytes, device_id, scan.depth_image
        )
        _render_image_card(
            "Aligned Depth",
            "Aligned Depth Jet Colormap",
            depth_bytes,
            depth_err,
        )
        return

    if view_mode == "Thermal IR":
        heat_bytes, heat_err = _safe_fetch_media(
            fetch_media_bytes, device_id, scan.heatmap_image
        )
        _render_image_card(
            "Thermal IR",
            "MLX90640 Thermal IR",
            heat_bytes,
            heat_err,
        )
        return

    # 3D Point Cloud (.ply) — lazy-loaded ONLY when this view mode is selected.
    with st.container(border=True):
        st.markdown("**3D Point Cloud (.ply)**")
        if not scan.topology_map:
            st.info(_MISSING_MEDIA_MESSAGE)
            return

        max_points = st.slider(
            "Point Density",
            min_value=5_000,
            max_value=40_000,
            value=20_000,
            step=5_000,
            key="explorer_ply_density",
        )
        ply_bytes, ply_err = _safe_fetch_media(
            fetch_media_bytes, device_id, scan.topology_map
        )
        if ply_err:
            st.warning(ply_err)
            return
        if not ply_bytes:
            st.info(_MISSING_MEDIA_MESSAGE)
            return

        try:
            cloud = parse_ply_bytes(ply_bytes, max_points=max_points)
        except PLYParseError as exc:
            st.warning(f"Unable to parse 3D point cloud: {exc}")
        else:
            if cloud.displayed_vertices == 0:
                st.info("Point cloud contains no valid non-zero depth vertices.")
            else:
                st.plotly_chart(
                    _build_point_cloud_figure(cloud),
                    width="stretch",
                )
                st.caption(
                    f"RealSense 3D Topology · Showing {cloud.displayed_vertices:,} "
                    f"of {cloud.valid_vertices:,} valid vertices "
                    f"({cloud.total_vertices:,} total)."
                )

        st.download_button(
            "Download .ply",
            data=ply_bytes,
            file_name=scan.topology_map,
            mime="application/octet-stream",
            key=f"download_ply_{device_id}_{scan.topology_map}",
        )


def _render_sensor_column(scan: ScanRecord, tz_name: str) -> None:
    # Voice transcription (text + provenance only; audio playback intentionally omitted)
    with st.container(border=True):
        st.markdown("**Voice Transcription**")
        cleaned_text = scan.transcription.strip()
        if cleaned_text:
            st.write(cleaned_text)
            provenance = (
                "Edited in Mobile App"
                if scan.has_custom_transcription
                else "On-Device Whisper"
            )
            st.caption(f"Source: {provenance}")
        else:
            st.caption("No voice transcription captured")

    # Mass (NAU7802)
    with st.container(border=True):
        st.markdown("**Mass (NAU7802)**")
        m1, m2 = st.columns(2)
        with m1:
            st.metric("Item Weight (Δ)", format_metric(scan.weight_delta, "g"))
        with m2:
            st.metric("Total Bin Weight", format_metric(scan.total_weight, "g"))
            if scan.total_weight is not None and abs(scan.total_weight) >= 1000.0:
                st.caption(f"{scan.total_weight / 1000.0:.2f} kg")

    # Climate (BME688)
    with st.container(border=True):
        st.markdown("**Climate (BME688)**")
        c1, c2, c3 = st.columns(3)
        with c1:
            st.metric("Temperature", format_metric(scan.temperature, "°C"))
            temp_f = celsius_to_fahrenheit(scan.temperature)
            if temp_f is not None:
                st.caption(f"{temp_f:.1f} °F")
        with c2:
            st.metric("Humidity", format_metric(scan.humidity, "% RH"))
        with c3:
            st.metric("Pressure", format_metric(scan.pressure, "kPa"))

    # Air Quality & Gas (BME688 BSEC)
    with st.container(border=True):
        st.markdown("**Air Quality & Gas (BME688 BSEC)**")
        g1, g2, g3 = st.columns(3)
        iaq_band, _severity_color = classify_iaq(scan.iaq)
        with g1:
            iaq_display = (
                f"{scan.iaq:.1f}" if scan.iaq is not None else "N/A"
            )
            st.metric("IAQ Index", iaq_display)
            st.caption(f"0–500 · {iaq_band}")
        with g2:
            st.metric("Equivalent CO₂", format_metric(scan.co2_eq, "ppm", decimals=1))
        with g3:
            st.metric("bVOC-eq / tVOC", format_metric(scan.tvoc, "ppm", decimals=2))

    # Raw Scan & File Metadata
    with st.expander("Raw Scan & File Metadata"):
        metadata_summary: dict[str, Any] = {
            "colorImage": scan.color_image,
            "depthImage": scan.depth_image,
            "heatmapImage": scan.heatmap_image,
            "topologyMap": scan.topology_map,
            "voiceRecording": scan.voice_recording,
            "deviceID": scan.device_id,
            "balena_uuid": scan.balena_uuid,
            "createdAt": format_timestamp(scan.created_at, tz_name),
            "lastModified": format_timestamp(scan.last_modified, tz_name),
            "app_annotation": scan.app_annotation,
        }
        if scan.commit_id:
            metadata_summary["commitID"] = scan.commit_id

        st.markdown("**Structured Metadata**")
        for field_name, field_value in metadata_summary.items():
            if field_name == "app_annotation":
                continue
            display_val = field_value if field_value is not None else "—"
            st.caption(f"`{field_name}`: {display_val}")

        if scan.app_annotation:
            st.markdown("**Mobile Annotations**")
            st.json(scan.app_annotation)

        st.markdown("**Raw API Payload**")
        st.json(scan.raw)


def _render_bundle_download(
    device_id: str,
    scan: ScanRecord,
    build_bundle_zip: Callable[[str, ScanRecord], bytes],
) -> None:
    bundle_key = (device_id, scan.color_image)
    stem = scan.color_image.rsplit(".", 1)[0]
    zip_filename = f"{device_id}_{stem}_bundle.zip"

    if st.session_state.get("prepared_bundle_key") == bundle_key:
        zip_bytes = st.session_state.get("prepared_bundle_bytes", b"")
        st.download_button(
            "Save Scan Bundle (.zip)",
            data=zip_bytes,
            file_name=zip_filename,
            mime="application/zip",
            type="primary",
            width="stretch",
            key=f"save_bundle_{device_id}_{scan.color_image}",
        )
        return

    if st.button(
        "Download Scan Bundle (.zip)",
        width="stretch",
        key=f"prepare_bundle_{device_id}_{scan.color_image}",
    ):
        try:
            with st.spinner("Building scan bundle..."):
                zip_bytes = build_bundle_zip(device_id, scan)
        except APIDriverError:
            st.error("Unable to assemble scan bundle from the API.")
        else:
            st.session_state["prepared_bundle_key"] = bundle_key
            st.session_state["prepared_bundle_bytes"] = zip_bytes
            st.rerun()


def render_scan_explorer(
    selected_bin: BinSummary,
    tz_name: str,
    fetch_scan_page: Callable[[str, int, int, str, str], ScanPage],
    fetch_media_bytes: Callable[[str, str], Optional[bytes]],
    build_bundle_zip: Callable[[str, ScanRecord], bytes],
    *,
    initial_scan_image: Optional[str] = None,
    live_follow: bool = False,
) -> Optional[str]:
    """Render Tab 1 (Multimodal Scan Showcase) and return active scan ``color_image``."""
    device_id = selected_bin.device_id

    if st.session_state.get("active_scan_bin_id") != device_id:
        st.session_state["active_scan_bin_id"] = device_id
        st.session_state["explorer_page"] = 1
        st.session_state.pop("active_scan_color_image", None)
        st.session_state["explorer_follow_latest"] = True
        if initial_scan_image:
            st.session_state["pending_initial_scan_image"] = initial_scan_image

    if "explorer_page" not in st.session_state:
        st.session_state["explorer_page"] = 1

    # Filter bar row (Trigger + From Date + Quick Jump placeholder populated after fetch)
    filter_col1, filter_col2, filter_col3 = st.columns([1.2, 1.1, 2.7])
    with filter_col1:
        trigger_filter = st.selectbox(
            "Trigger Filter",
            options=list(TRIGGER_OPTIONS),
            key="explorer_trigger_filter",
        )
    with filter_col2:
        from_date = st.date_input(
            "From Date",
            value=date(2023, 1, 1),
            key="explorer_from_date",
        )

    after_date = (
        from_date.strftime("%Y-%m-%d")
        if isinstance(from_date, date)
        else "2023-01-01"
    )
    if st.session_state.get("explorer_last_after_date") != after_date:
        st.session_state["explorer_last_after_date"] = after_date
        st.session_state["explorer_page"] = 1
        st.session_state.pop("active_scan_color_image", None)

    current_page = max(1, int(st.session_state.get("explorer_page", 1)))

    try:
        scan_page = fetch_scan_page(
            device_id,
            current_page,
            EXPLORER_PAGE_SIZE,
            after_date,
            "00:00:00",
        )
    except APIDriverError:
        st.error("Unable to retrieve scan metadata from the API. Please try refreshing.")
        return None

    total_pages = max(1, int(scan_page.pages or 1))
    if current_page > total_pages:
        st.session_state["explorer_page"] = total_pages
        current_page = total_pages
        try:
            scan_page = fetch_scan_page(
                device_id,
                current_page,
                EXPLORER_PAGE_SIZE,
                after_date,
                "00:00:00",
            )
        except APIDriverError:
            st.error("Unable to retrieve scan metadata from the API.")
            return None

    if not scan_page.items:
        if selected_bin.scan_count == 0:
            st.info(f"No scans have been uploaded yet for {selected_bin.display_name}.")
        else:
            st.info("No scans match the selected date filter.")
        return None

    if trigger_filter == "Lid-Triggered":
        filtered_items = [s for s in scan_page.items if s.user_trigger is True]
    elif trigger_filter == "Scheduled":
        filtered_items = [s for s in scan_page.items if s.user_trigger is False]
    else:
        filtered_items = list(scan_page.items)

    if not filtered_items:
        st.info(
            f"No {trigger_filter.lower()} scans found on page {scan_page.page} of {total_pages}."
        )
        if total_pages > 1:
            chosen_page = st.selectbox(
                "Switch Page",
                options=list(range(1, total_pages + 1)),
                index=current_page - 1,
                key="explorer_empty_page_switch",
            )
            if chosen_page != current_page:
                st.session_state["explorer_page"] = chosen_page
                st.rerun()
        return None

    # Resolve anchored scan index by color_image so new arrivals never silently jump
    items_by_image = {s.color_image: idx for idx, s in enumerate(filtered_items)}
    pending_initial = st.session_state.pop("pending_initial_scan_image", None)
    select_edge = st.session_state.pop("explorer_select_edge", None)

    follow_latest = bool(
        live_follow and st.session_state.get("explorer_follow_latest", True)
    )

    if pending_initial and pending_initial in items_by_image:
        active_index = items_by_image[pending_initial]
        st.session_state["explorer_follow_latest"] = False
    elif select_edge == "last":
        active_index = len(filtered_items) - 1
    elif select_edge == "first":
        active_index = 0
    elif follow_latest and current_page == 1:
        active_index = 0
    else:
        anchored_image = st.session_state.get("active_scan_color_image")
        active_index = items_by_image.get(anchored_image, 0) if anchored_image else 0

    scan = filtered_items[active_index]
    st.session_state["active_scan_color_image"] = scan.color_image

    # Quick Jump Scan selectbox in the 3rd filter column
    quick_labels = {
        s.color_image: _format_quick_jump_label(s, tz_name)
        for s in filtered_items
    }
    st.session_state["explorer_quick_jump"] = scan.color_image

    def _on_quick_jump_change() -> None:
        chosen = st.session_state.get("explorer_quick_jump")
        if chosen:
            st.session_state["active_scan_color_image"] = chosen
            st.session_state["explorer_follow_latest"] = (
                current_page == 1 and chosen == filtered_items[0].color_image
            )

    with filter_col3:
        st.selectbox(
            "Quick Jump Scan",
            options=[s.color_image for s in filtered_items],
            format_func=lambda img: quick_labels.get(img, img),
            key="explorer_quick_jump",
            on_change=_on_quick_jump_change,
        )

    # Horizontal navigation stepper (disabled cleanly at boundaries)
    at_latest = current_page <= 1 and active_index <= 0
    at_oldest = current_page >= total_pages and active_index >= len(filtered_items) - 1

    def _go_latest() -> None:
        st.session_state["explorer_page"] = 1
        st.session_state.pop("active_scan_color_image", None)
        st.session_state["explorer_select_edge"] = "first"
        st.session_state["explorer_follow_latest"] = True

    def _go_newer() -> None:
        if active_index > 0:
            target = filtered_items[active_index - 1].color_image
            st.session_state["active_scan_color_image"] = target
            st.session_state["explorer_follow_latest"] = (
                current_page == 1 and active_index - 1 == 0
            )
        elif current_page > 1:
            st.session_state["explorer_page"] = current_page - 1
            st.session_state.pop("active_scan_color_image", None)
            st.session_state["explorer_select_edge"] = "last"
            st.session_state["explorer_follow_latest"] = False

    def _go_older() -> None:
        if active_index < len(filtered_items) - 1:
            target = filtered_items[active_index + 1].color_image
            st.session_state["active_scan_color_image"] = target
            st.session_state["explorer_follow_latest"] = False
        elif current_page < total_pages:
            st.session_state["explorer_page"] = current_page + 1
            st.session_state.pop("active_scan_color_image", None)
            st.session_state["explorer_select_edge"] = "first"
            st.session_state["explorer_follow_latest"] = False

    if total_pages > 1:
        nav_cols = st.columns([1.1, 1.1, 2.2, 1.2, 1.1], vertical_alignment="center")
        c_latest, c_newer, c_pos, c_page, c_older = nav_cols
    else:
        nav_cols = st.columns([1.1, 1.1, 3.4, 1.1], vertical_alignment="center")
        c_latest, c_newer, c_pos, c_older = nav_cols
        c_page = None

    with c_latest:
        st.button(
            "⏮ Latest",
            disabled=at_latest,
            width="stretch",
            on_click=_go_latest,
            key="nav_latest_btn",
        )
    with c_newer:
        st.button(
            "◀ Newer",
            disabled=at_latest,
            width="stretch",
            on_click=_go_newer,
            key="nav_newer_btn",
        )
    with c_pos:
        if trigger_filter == "All Scans":
            global_k = (current_page - 1) * scan_page.size + active_index + 1
            global_n = max(scan_page.total, len(filtered_items))
            st.markdown(f"**Scan {global_k:,} of {global_n:,}**")
        else:
            st.markdown(
                f"**Scan {active_index + 1:,} of {len(filtered_items):,}** "
                f"({trigger_filter} · page {current_page}/{total_pages})"
            )

    if c_page is not None:
        with c_page:
            st.session_state["explorer_page_picker"] = current_page

            def _on_page_pick() -> None:
                picked = int(st.session_state.get("explorer_page_picker", 1))
                if picked != current_page:
                    st.session_state["explorer_page"] = picked
                    st.session_state.pop("active_scan_color_image", None)
                    st.session_state["explorer_select_edge"] = "first"
                    st.session_state["explorer_follow_latest"] = False

            st.selectbox(
                "Page",
                options=list(range(1, total_pages + 1)),
                format_func=lambda p: f"Page {p} / {total_pages}",
                key="explorer_page_picker",
                label_visibility="collapsed",
                on_change=_on_page_pick,
            )

    with c_older:
        st.button(
            "Older ▶",
            disabled=at_oldest,
            width="stretch",
            on_click=_go_older,
            key="nav_older_btn",
        )

    st.divider()

    # Scan Header
    hdr_left, hdr_right = st.columns([3.2, 1.3], vertical_alignment="top")
    with hdr_left:
        st.subheader(selected_bin.display_name)
        capture_local = format_timestamp(scan.capture_time_utc, tz_name)
        capture_utc = format_timestamp(scan.capture_time_utc, "UTC")
        if tz_name != "UTC" and scan.capture_time_utc is not None:
            st.markdown(f"**Captured:** {capture_local}")
            st.caption(f"UTC: {capture_utc}")
        else:
            st.markdown(f"**Captured:** {capture_local}")

        badge_parts = [f"Trigger: {_trigger_badge_text(scan.user_trigger)}"]
        if scan.created_at is not None:
            badge_parts.append(
                f"Ingested: {format_timestamp(scan.created_at, tz_name)}"
            )
        delay_min = compute_upload_delay_minutes(scan.capture_time_utc, scan.created_at)
        if delay_min is not None and delay_min > 5.0:
            badge_parts.append(_format_delay_badge(delay_min))

        ann_summary = summarize_annotations(scan.app_annotation, scan.annotated)
        if (
            ann_summary.get("is_empty_bucket")
            or ann_summary.get("labels")
            or scan.annotated
        ):
            summary_text = str(ann_summary.get("summary_text") or "Annotated")
            badge_parts.append(f"Ground Truth: {summary_text}")

        st.caption(" · ".join(badge_parts))

    with hdr_right:
        _render_bundle_download(device_id, scan, build_bundle_zip)

    # Responsive 2-column showcase layout
    vis_col, sensor_col = st.columns([1.55, 1], gap="large")
    with vis_col:
        _render_visual_column(device_id, scan, fetch_media_bytes)
    with sensor_col:
        _render_sensor_column(scan, tz_name)

    return scan.color_image
