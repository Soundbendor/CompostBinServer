"""Streamlit entrypoint for the OSU Smart Compost Data Explorer."""

import logging
from pathlib import Path
from typing import Optional

import streamlit as st

from api_driver import APIDriver, APIDriverError
from auth import require_authenticated_user
from models import BinSummary, ScanPage, ScanRecord
from views.fleet_overview import render_fleet_overview
from views.scan_explorer import render_scan_explorer
from views.sidebar import render_sidebar
from views.trends import render_trends

logger = logging.getLogger(__name__)
LOGO_PATH = Path(__file__).resolve().parent / "assets" / "soundbendor_logo_darkBG.png"
VIEW_OPTIONS = ("Scan Explorer", "Bin Trends", "Fleet Overview")


@st.cache_resource
def get_api_driver() -> APIDriver:
    """Create a single cached APIDriver per server process to reuse HTTP connections."""
    return APIDriver()


@st.cache_data(ttl=30, max_entries=64)
def cached_fleet_summary(_api: APIDriver) -> list[BinSummary]:
    """Fetch and briefly cache fleet device summaries."""
    return _api.get_fleet_summary()


@st.cache_data(ttl=30, max_entries=64)
def cached_scan_page(
    _api: APIDriver,
    device_id: str,
    page: int = 1,
    size: int = 50,
    after_date: str = "2023-01-01",
    after_time: str = "00:00:00",
) -> ScanPage:
    """Fetch and briefly cache a paginated page of scans for a bin."""
    return _api.get_scan_page(
        device_id,
        page=page,
        size=size,
        after_date=after_date,
        after_time=after_time,
    )


@st.cache_data(ttl=600, max_entries=128)
def cached_media_bytes(
    _api: APIDriver,
    device_id: str,
    filename: str,
) -> Optional[bytes]:
    """Fetch and cache immutable scan media bytes (returns None on 404)."""
    return _api.get_media_bytes(device_id, filename)


def _read_query_param(name: str) -> Optional[str]:
    try:
        value = st.query_params.get(name)
    except Exception:
        return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _sync_query_params(
    device_id: Optional[str],
    scan_color_image: Optional[str],
) -> None:
    try:
        if device_id:
            if st.query_params.get("bin") != device_id:
                st.query_params["bin"] = device_id
        if scan_color_image:
            if st.query_params.get("scan") != scan_color_image:
                st.query_params["scan"] = scan_color_image
        elif "scan" in st.query_params:
            del st.query_params["scan"]
    except Exception:
        # Query parameter updates may be unavailable inside isolated fragment reruns.
        pass


def main() -> None:
    st.set_page_config(page_title="OSU Smart Compost Data Explorer", layout="wide")
    if LOGO_PATH.is_file():
        st.logo(str(LOGO_PATH), size="large")

    user = require_authenticated_user()
    if user is None:
        st.stop()

    st.title("OSU Smart Compost Data Explorer")

    try:
        api = get_api_driver()
    except RuntimeError:
        logger.error("Failed to initialize API driver due to missing configuration.")
        st.error(
            "Server API configuration is incomplete. Contact an administrator."
        )
        st.stop()

    initial_bin = _read_query_param("bin")
    initial_scan = _read_query_param("scan")

    try:
        bins = cached_fleet_summary(api)
    except APIDriverError:
        st.error(
            "Unable to load the fleet summary from the API. Please try refreshing."
        )
        bins = []

    sidebar_state = render_sidebar(bins, initial_bin_id=initial_bin)

    def _fetch_cached_page(
        device_id: str,
        page: int,
        size: int,
        after_date: str,
        after_time: str,
    ) -> ScanPage:
        return cached_scan_page(
            api,
            device_id,
            page=page,
            size=size,
            after_date=after_date,
            after_time=after_time,
        )

    def _fetch_live_page(
        device_id: str,
        page: int,
        size: int,
        after_date: str,
        after_time: str,
    ) -> ScanPage:
        return api.get_scan_page(
            device_id,
            page=page,
            size=size,
            after_date=after_date,
            after_time=after_time,
        )

    def _fetch_media(device_id: str, filename: str) -> Optional[bytes]:
        return cached_media_bytes(api, device_id, filename)

    def _build_bundle(device_id: str, scan: ScanRecord) -> bytes:
        return api.build_scan_bundle_zip(device_id, scan)

    def _jump_to_bin(target_device_id: str) -> None:
        st.session_state["pending_bin_id"] = target_device_id
        st.session_state["pending_active_view"] = "Scan Explorer"
        st.session_state["fleet_table_version"] = (
            int(st.session_state.get("fleet_table_version", 0)) + 1
        )
        st.rerun()

    pending_view = st.session_state.pop("pending_active_view", None)
    if pending_view in VIEW_OPTIONS:
        st.session_state["active_view_tab"] = pending_view
    elif st.session_state.get("active_view_tab") not in VIEW_OPTIONS:
        st.session_state["active_view_tab"] = st.session_state.get(
            "last_active_view", "Scan Explorer"
        )

    selected_view = st.segmented_control(
        "Console View",
        options=list(VIEW_OPTIONS),
        selection_mode="single",
        key="active_view_tab",
        label_visibility="collapsed",
    )
    active_view = (
        selected_view
        if selected_view in VIEW_OPTIONS
        else st.session_state.get("last_active_view", "Scan Explorer")
    )
    st.session_state["last_active_view"] = active_view
    st.divider()

    if active_view == "Scan Explorer":
        if sidebar_state.selected_bin is None:
            st.info("Select a bin from the sidebar once scans have been uploaded.")
        elif sidebar_state.live_follow:

            @st.fragment(run_every="10s")
            def _live_scan_explorer_fragment() -> None:
                active_scan = render_scan_explorer(
                    sidebar_state.selected_bin,
                    sidebar_state.tz_name,
                    _fetch_live_page,
                    _fetch_media,
                    _build_bundle,
                    initial_scan_image=initial_scan,
                    live_follow=True,
                )
                _sync_query_params(sidebar_state.selected_bin.device_id, active_scan)

            _live_scan_explorer_fragment()
        else:
            active_scan = render_scan_explorer(
                sidebar_state.selected_bin,
                sidebar_state.tz_name,
                _fetch_cached_page,
                _fetch_media,
                _build_bundle,
                initial_scan_image=initial_scan,
                live_follow=False,
            )
            _sync_query_params(sidebar_state.selected_bin.device_id, active_scan)
    elif active_view == "Bin Trends":
        if sidebar_state.selected_bin is None:
            st.info("Select a bin from the sidebar to inspect longitudinal trends.")
        else:
            render_trends(
                sidebar_state.selected_bin,
                sidebar_state.tz_name,
                _fetch_cached_page,
            )
    else:
        render_fleet_overview(bins, sidebar_state.tz_name, _jump_to_bin)


if __name__ == "__main__":
    main()
