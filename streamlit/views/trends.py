"""Tab 2 — Longitudinal Bin Trends charts, scan log table, and CSV export."""

from collections.abc import Callable
from typing import Optional
from zoneinfo import ZoneInfo

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from api_driver import APIDriverError
from models import BinSummary, ScanPage, ScanRecord, format_timestamp

MAX_TREND_SCANS = 150
TREND_PAGE_SIZE = 50


def _trigger_label(user_trigger: Optional[bool]) -> str:
    if user_trigger is True:
        return "Lid-Triggered"
    if user_trigger is False:
        return "Scheduled"
    return "Legacy"


def _fetch_recent_scans(
    device_id: str,
    fetch_scan_page: Callable[[str, int, int, str, str], ScanPage],
    *,
    max_scans: int = MAX_TREND_SCANS,
) -> list[ScanRecord]:
    scans: list[ScanRecord] = []
    max_pages = max(1, (max_scans + TREND_PAGE_SIZE - 1) // TREND_PAGE_SIZE)
    for page_num in range(1, max_pages + 1):
        page = fetch_scan_page(
            device_id,
            page_num,
            TREND_PAGE_SIZE,
            "2023-01-01",
            "00:00:00",
        )
        if not page.items:
            break
        scans.extend(page.items)
        if len(scans) >= max_scans or page_num >= max(1, page.pages):
            break
    return scans[:max_scans]


def _build_trends_dataframe(scans: list[ScanRecord], tz_name: str) -> pd.DataFrame:
    tz = ZoneInfo(tz_name)
    records = []
    for scan in scans:
        ts_utc = scan.capture_time_utc or scan.created_at
        ts_local = ts_utc.astimezone(tz) if ts_utc is not None else None
        records.append(
            {
                "timestamp": ts_local,
                "Timestamp": format_timestamp(ts_utc, tz_name),
                "Trigger": _trigger_label(scan.user_trigger),
                "Total Weight (g)": scan.total_weight,
                "Item Weight Δ (g)": scan.weight_delta,
                "Temperature (°C)": scan.temperature,
                "Humidity (% RH)": scan.humidity,
                "Pressure (kPa)": scan.pressure,
                "IAQ": scan.iaq,
                "CO₂-eq (ppm)": scan.co2_eq,
                "bVOC-eq (ppm)": scan.tvoc,
                "Transcription": scan.transcription or "",
                "Color Image": scan.color_image,
            }
        )
    df = pd.DataFrame(records)
    if not df.empty and df["timestamp"].notna().any():
        df = df.sort_values("timestamp", ascending=True, na_position="last").reset_index(
            drop=True
        )
    return df


_TRANSPARENT_LEGEND = dict(
    orientation="h",
    yanchor="bottom",
    y=1.02,
    xanchor="right",
    x=1,
    bgcolor="rgba(0,0,0,0)",
    borderwidth=0,
)


def _build_weight_chart(df: pd.DataFrame) -> go.Figure:
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=df["timestamp"],
            y=df["Total Weight (g)"],
            mode="lines+markers",
            name="Total Weight (g)",
            line=dict(width=2.5, color="#38BDF8"),
            marker=dict(size=5, color="#38BDF8"),
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Bar(
            x=df["timestamp"],
            y=df["Item Weight Δ (g)"],
            name="Item Weight Δ (g)",
            marker=dict(color="#F59E0B"),
            opacity=0.65,
        ),
        secondary_y=True,
    )
    fig.update_layout(
        title="Mass & Item Deposits Over Time (NAU7802)",
        hovermode="x unified",
        height=340,
        margin=dict(l=10, r=10, t=55, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        legend=_TRANSPARENT_LEGEND,
    )
    fig.update_yaxes(title_text="Total Weight (g)", secondary_y=False)
    fig.update_yaxes(title_text="Item Weight Δ (g)", secondary_y=True)
    return fig


def _build_climate_chart(df: pd.DataFrame) -> go.Figure:
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(
        go.Scatter(
            x=df["timestamp"],
            y=df["Temperature (°C)"],
            mode="lines+markers",
            name="Temperature (°C)",
            line=dict(width=2.5, color="#F97316"),
            marker=dict(size=5, color="#F97316"),
        ),
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=df["timestamp"],
            y=df["Humidity (% RH)"],
            mode="lines+markers",
            name="Humidity (% RH)",
            line=dict(width=2.5, dash="dot", color="#38BDF8"),
            marker=dict(size=5, color="#38BDF8"),
        ),
        secondary_y=True,
    )
    fig.update_layout(
        title="Bin Microclimate Over Time (BME688)",
        hovermode="x unified",
        height=340,
        margin=dict(l=10, r=10, t=55, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        legend=_TRANSPARENT_LEGEND,
    )
    fig.update_yaxes(title_text="Temperature (°C)", secondary_y=False)
    fig.update_yaxes(title_text="Humidity (% RH)", secondary_y=True)
    return fig


def _build_gas_chart(df: pd.DataFrame) -> go.Figure:
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.1,
        specs=[[{"secondary_y": True}], [{"secondary_y": False}]],
    )
    fig.add_trace(
        go.Scatter(
            x=df["timestamp"],
            y=df["IAQ"],
            mode="lines+markers",
            name="IAQ Index (0–500)",
            line=dict(width=2.5, color="#A855F7"),
            marker=dict(size=5, color="#A855F7"),
        ),
        row=1,
        col=1,
        secondary_y=False,
    )
    fig.add_trace(
        go.Scatter(
            x=df["timestamp"],
            y=df["bVOC-eq (ppm)"],
            mode="lines+markers",
            name="bVOC-eq (ppm)",
            line=dict(width=2, dash="dash", color="#22C55E"),
            marker=dict(size=5, color="#22C55E"),
        ),
        row=1,
        col=1,
        secondary_y=True,
    )
    fig.add_trace(
        go.Scatter(
            x=df["timestamp"],
            y=df["CO₂-eq (ppm)"],
            mode="lines+markers",
            name="CO₂-eq (ppm)",
            line=dict(width=2.5, color="#38BDF8"),
            marker=dict(size=5, color="#38BDF8"),
        ),
        row=2,
        col=1,
    )
    fig.update_layout(
        title="Air Quality & Gas Telemetry Over Time (BME688 BSEC)",
        hovermode="x unified",
        height=440,
        margin=dict(l=10, r=10, t=55, b=10),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        legend=_TRANSPARENT_LEGEND,
    )
    fig.update_yaxes(title_text="IAQ", row=1, col=1, secondary_y=False)
    fig.update_yaxes(title_text="bVOC-eq (ppm)", row=1, col=1, secondary_y=True)
    fig.update_yaxes(title_text="CO₂-eq (ppm)", row=2, col=1)
    return fig


def render_trends(
    selected_bin: BinSummary,
    tz_name: str,
    fetch_scan_page: Callable[[str, int, int, str, str], ScanPage],
) -> None:
    """Render longitudinal weight, climate, and gas trends plus CSV export."""
    st.subheader(f"Longitudinal Trends — {selected_bin.display_name}")

    try:
        scans = _fetch_recent_scans(selected_bin.device_id, fetch_scan_page)
    except APIDriverError:
        st.error("Unable to load scan history from the API. Please try refreshing.")
        return

    if not scans:
        st.info("No scans are available yet for this bin.")
        return

    st.caption(
        f"Showing the most recent {len(scans):,} scans for `{selected_bin.device_id}` "
        f"(timezone: {tz_name})."
    )

    df = _build_trends_dataframe(scans, tz_name)

    if df["timestamp"].notna().any():
        plot_df = df.dropna(subset=["timestamp"])
        st.plotly_chart(_build_weight_chart(plot_df), width="stretch")
        st.plotly_chart(_build_climate_chart(plot_df), width="stretch")
        st.plotly_chart(_build_gas_chart(plot_df), width="stretch")
    else:
        st.info("Scan timestamps are unavailable for plotting trend charts.")

    st.subheader("Recent Scan Log")
    display_columns = [
        "Timestamp",
        "Trigger",
        "Item Weight Δ (g)",
        "Total Weight (g)",
        "Temperature (°C)",
        "Humidity (% RH)",
        "Pressure (kPa)",
        "IAQ",
        "CO₂-eq (ppm)",
        "bVOC-eq (ppm)",
        "Transcription",
        "Color Image",
    ]
    display_df = df[display_columns].iloc[::-1].reset_index(drop=True)
    st.dataframe(display_df, hide_index=True, width="stretch")

    csv_bytes = display_df.to_csv(index=False).encode("utf-8")
    st.download_button(
        "Download Bin History (.csv)",
        data=csv_bytes,
        file_name=f"{selected_bin.device_id}_history.csv",
        mime="text/csv",
        key=f"download_history_csv_{selected_bin.device_id}",
    )
