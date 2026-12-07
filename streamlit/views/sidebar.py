"""Sidebar navigation, bin selector, timezone, refresh, and live follow controls."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import streamlit as st

from models import BinSummary

SORT_OPTIONS = ("Recent Activity", "Name (A-Z)", "Most Scans")
TIMEZONE_OPTIONS = ("America/Los_Angeles", "UTC")

_MIN_UTC = datetime.min.replace(tzinfo=timezone.utc)

_NAME_SOURCE_LABELS = {
    "openbalena_live": "OpenBalena",
    "openbalena_enrolled": "OpenBalena (cached)",
    "legacy_alias": "Legacy Alias",
    "device_id": "Unaliased",
}


@dataclass(frozen=True)
class SidebarState:
    """User-selected sidebar controls returned to the main app layout."""

    selected_bin: Optional[BinSummary]
    sort_by: str
    tz_name: str
    live_follow: bool


def format_name_source(name_source: str) -> str:
    """Map internal naming provenance codes to concise human-readable labels."""
    return _NAME_SOURCE_LABELS.get(name_source, "Unaliased")


def sort_bins(bins: list[BinSummary], sort_by: str) -> list[BinSummary]:
    """Return a newly sorted list of bins according to the selected sidebar mode."""
    if sort_by == "Name (A-Z)":
        return sorted(
            bins,
            key=lambda b: (b.display_name.lower(), b.device_id),
        )
    if sort_by == "Most Scans":
        return sorted(
            bins,
            key=lambda b: (-b.scan_count, b.display_name.lower(), b.device_id),
        )
    # Default: Recent Activity
    return sorted(
        bins,
        key=lambda b: (
            b.latest_scan_at is not None,
            b.latest_scan_at or _MIN_UTC,
            b.scan_count,
        ),
        reverse=True,
    )


def _reset_scan_selection_for_bin_change() -> None:
    """Reset scan pagination/anchor state when the user picks a different bin."""
    st.session_state["explorer_page"] = 1
    st.session_state.pop("active_scan_color_image", None)
    st.session_state["explorer_follow_latest"] = True
    st.session_state.pop("prepared_bundle_key", None)
    st.session_state.pop("prepared_bundle_bytes", None)


def render_sidebar(
    bins: list[BinSummary],
    *,
    initial_bin_id: Optional[str] = None,
) -> SidebarState:
    """Render bin selection and display controls below the auth.py user block."""
    selected_bin: Optional[BinSummary] = None

    with st.sidebar:
        st.subheader("Bin Selection")
        sort_by = st.selectbox(
            "Sort bins by",
            options=list(SORT_OPTIONS),
            key="sidebar_sort_by",
        )

        sorted_bins = sort_bins(bins, sort_by)
        bins_by_id = {b.device_id: b for b in sorted_bins}

        if sorted_bins:
            # Handle one-shot jump requests from Fleet Overview before rendering widget.
            pending_bin_id = st.session_state.pop("pending_bin_id", None)
            if isinstance(pending_bin_id, str) and pending_bin_id in bins_by_id:
                st.session_state["selected_bin_id"] = pending_bin_id
                _reset_scan_selection_for_bin_change()

            current_selection = st.session_state.get("selected_bin_id")
            if current_selection not in bins_by_id:
                if initial_bin_id and initial_bin_id in bins_by_id:
                    st.session_state["selected_bin_id"] = initial_bin_id
                else:
                    st.session_state["selected_bin_id"] = sorted_bins[0].device_id

            now_utc = datetime.now(timezone.utc)
            labels_by_id = {
                b.device_id: b.format_selector_label(now=now_utc)
                for b in sorted_bins
            }

            selected_id = st.selectbox(
                "Active Bin",
                options=[b.device_id for b in sorted_bins],
                format_func=lambda dev_id: labels_by_id.get(dev_id, dev_id),
                key="selected_bin_id",
                on_change=_reset_scan_selection_for_bin_change,
            )
            selected_bin = bins_by_id.get(selected_id)

            if selected_bin is not None:
                st.caption(f"Serial: `{selected_bin.device_id}`")
                st.caption(f"Source: {format_name_source(selected_bin.name_source)}")

                status_parts: list[str] = []
                if selected_bin.is_online is True:
                    status_parts.append("Online")
                elif selected_bin.is_online is False:
                    status_parts.append("Offline")
                if selected_bin.bme688_state:
                    status_parts.append(f"BME688: {selected_bin.bme688_state}")
                if status_parts:
                    st.caption(" | ".join(status_parts))

                st.caption(f"Scans: {selected_bin.scan_count:,}")
        else:
            st.info("No bins with uploaded scans were found.")

        st.divider()
        st.subheader("Display & Sync")

        tz_name = st.selectbox(
            "Timezone",
            options=list(TIMEZONE_OPTIONS),
            key="sidebar_tz_name",
        )

        if st.button("Refresh Data", width="stretch"):
            st.cache_data.clear()
            st.session_state.pop("prepared_bundle_key", None)
            st.session_state.pop("prepared_bundle_bytes", None)
            st.rerun()

        live_follow = st.toggle(
            "Live Demo Follow (10s)",
            value=False,
            key="sidebar_live_follow",
            help="Automatically polls every 10 seconds for newly uploaded scans.",
        )

    return SidebarState(
        selected_bin=selected_bin,
        sort_by=sort_by,
        tz_name=tz_name,
        live_follow=bool(live_follow),
    )
