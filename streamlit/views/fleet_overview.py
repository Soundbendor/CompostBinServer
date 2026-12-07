"""Tab 3 — Fleet Overview KPIs, sortable bin inventory, and bin switcher."""

from collections.abc import Callable
from datetime import datetime, timedelta, timezone

import pandas as pd
import streamlit as st

from models import BinSummary, format_relative_age, format_timestamp
from views.sidebar import format_name_source


def _format_status_cell(bin_summary: BinSummary) -> str:
    parts: list[str] = []
    if bin_summary.is_online is True:
        parts.append("Online")
    elif bin_summary.is_online is False:
        parts.append("Offline")
    if bin_summary.bme688_state:
        parts.append(f"BME688: {bin_summary.bme688_state}")
    return " · ".join(parts) if parts else "—"


def render_fleet_overview(
    bins: list[BinSummary],
    tz_name: str,
    on_jump_to_bin: Callable[[str], None],
) -> None:
    """Render fleet-wide KPI metrics, sortable bin table, and quick bin jump."""
    st.subheader("Fleet Overview")

    if not bins:
        st.info("No bins with uploaded scans were found in the fleet.")
        return

    now_utc = datetime.now(timezone.utc)
    cutoff_7d = now_utc - timedelta(days=7)

    total_bins = len(bins)
    active_last_7d = sum(
        1
        for b in bins
        if b.latest_scan_at is not None and b.latest_scan_at >= cutoff_7d
    )
    total_scans = sum(b.scan_count for b in bins)
    openbalena_managed = sum(
        1
        for b in bins
        if b.name_source in ("openbalena_live", "openbalena_enrolled")
    )

    kpi1, kpi2, kpi3, kpi4 = st.columns(4)
    kpi1.metric("Total Bins", f"{total_bins:,}")
    kpi2.metric("Active Last 7d", f"{active_last_7d:,}")
    kpi3.metric("Total Scans", f"{total_scans:,}")
    kpi4.metric("OpenBalena-Managed Bins", f"{openbalena_managed:,}")

    rows = []
    for b in bins:
        latest_ts = (
            f"{format_timestamp(b.latest_scan_at, tz_name)} "
            f"({format_relative_age(b.latest_scan_at, now=now_utc)})"
            if b.latest_scan_at is not None
            else "No scans yet"
        )
        rows.append(
            {
                "Bin Name": b.display_name,
                "Serial": b.device_id,
                "Source": format_name_source(b.name_source),
                "Online / BME688": _format_status_cell(b),
                "Scan Count": int(b.scan_count),
                "Latest Scan Time": latest_ts,
                "Latest Total Weight (g)": (
                    round(float(b.latest_total_weight), 1)
                    if b.latest_total_weight is not None
                    else None
                ),
            }
        )

    fleet_df = pd.DataFrame(rows)
    st.dataframe(fleet_df, hide_index=True, width="stretch")

    st.divider()
    st.markdown("**Jump to Bin**")
    labels_by_id = {
        b.device_id: f"{b.display_name} ({b.device_id}) — {b.scan_count:,} scans"
        for b in bins
    }
    jump_col1, jump_col2 = st.columns([3, 1], vertical_alignment="bottom")
    with jump_col1:
        target_bin_id = st.selectbox(
            "Jump to Bin",
            options=[b.device_id for b in bins],
            format_func=lambda dev_id: labels_by_id.get(dev_id, dev_id),
            key="fleet_jump_bin_select",
            label_visibility="collapsed",
        )
    with jump_col2:
        if st.button(
            "Jump to Bin",
            type="primary",
            width="stretch",
            key="fleet_jump_bin_button",
        ):
            on_jump_to_bin(target_bin_id)
