import logging
from typing import Any, Optional

import pandas as pd
import streamlit as st

from api_driver import APIDriver, APIDriverError
from auth import require_authenticated_user

logger = logging.getLogger(__name__)


@st.cache_resource
def get_api_driver() -> APIDriver:
    """Create a single cached APIDriver per server process to reuse HTTP connections."""
    return APIDriver()


def _fmt_metric(value: Any, unit: str) -> str:
    if value is None:
        return "N/A"
    try:
        return f"{round(float(value), 2)} {unit}"
    except (TypeError, ValueError):
        return "N/A"


def _fmt_text(value: Any) -> str:
    if value is None:
        return "N/A"
    text = str(value).strip()
    return text if text else "N/A"


class StreamlitPage:
    def __init__(self, api: APIDriver) -> None:
        self.api = api
        if "currentDetection" not in st.session_state:
            st.session_state["currentDetection"] = 1

    def changed_selected_device(self) -> None:
        st.session_state["currentDetection"] = 1

    def refresh_devices(self) -> None:
        st.session_state.pop("deviceList", None)

    def select_device(self) -> Optional[str]:
        if "deviceList" not in st.session_state:
            try:
                st.session_state["deviceList"] = self.api.get_device_list()
            except APIDriverError:
                st.error(
                    "Unable to load the device list from the API. "
                    "Please try refreshing."
                )
                return None

        device_map = st.session_state.get("deviceList", {})
        if not device_map:
            st.info("No bins with uploaded scans were found.")
            return None

        return st.selectbox(
            "Device ID",
            list(device_map.keys()),
            on_change=self.changed_selected_device,
        )

    def go_back_one(self) -> None:
        st.session_state["currentDetection"] += 1

    def go_forward_one(self) -> None:
        if st.session_state["currentDetection"] > 1:
            st.session_state["currentDetection"] -= 1

    def display_detection(self, device_id: str) -> None:
        try:
            latest_detect = self.api.get_detection(
                device_id, st.session_state["currentDetection"]
            )
        except APIDriverError:
            st.error("Unable to retrieve scan data from the API.")
            return

        if latest_detect is None:
            st.warning("No earlier scan exists for this bin.")
            if st.session_state["currentDetection"] > 1:
                self.go_forward_one()
            return

        st.write(f"#### Scan Capture Time: {latest_detect.get('date', 'Unknown timestamp')}")
        nav_col1, nav_col2, _ = st.columns([1, 1, 6])
        with nav_col1:
            st.button("Go Back One", type="primary", on_click=self.go_back_one)
        with nav_col2:
            st.button(
                "Go Forward One",
                type="primary",
                disabled=st.session_state["currentDetection"] <= 1,
                on_click=self.go_forward_one,
            )

        col1, col2 = st.columns([2.3, 1], gap="medium")
        with col1:
            st.image(latest_detect["image_bytes"], use_container_width=True)
        with col2:
            st.write("### Sensor Values:")

            data = {
                "Reading": [
                    "Item Weight",
                    "Total Weight",
                    "Temperature",
                    "Humidity",
                    "Pressure",
                    "Equivalent CO2",
                    "tVOC",
                    "Transcription",
                ],
                "Value": [
                    _fmt_metric(latest_detect.get("weight_delta"), "g"),
                    _fmt_metric(latest_detect.get("total_weight"), "g"),
                    _fmt_metric(latest_detect.get("temperature"), "°C"),
                    _fmt_metric(latest_detect.get("humidity"), "%"),
                    _fmt_metric(latest_detect.get("pressure"), "kPa"),
                    _fmt_metric(latest_detect.get("co2_eq"), "ppm"),
                    _fmt_metric(latest_detect.get("tvoc"), "ppm"),
                    _fmt_text(latest_detect.get("transcription")),
                ],
            }

            data_frame = pd.DataFrame(data)
            st.dataframe(data_frame, hide_index=True, use_container_width=True)

            commit_id = latest_detect.get("commitID")
            if commit_id:
                st.caption(f"Commit ID: {commit_id}")


def main() -> None:
    st.set_page_config(page_title="OSU Smart Compost Data Explorer", layout="wide")

    user = require_authenticated_user()
    if user is None:
        st.stop()

    st.write("## 🍕 OSU Food Detection Viewer")

    try:
        api = get_api_driver()
    except RuntimeError:
        logger.error("Failed to initialize API driver due to missing configuration.")
        st.error(
            "Server API configuration is incomplete. Contact an administrator."
        )
        st.stop()

    page = StreamlitPage(api)

    with st.sidebar:
        if st.button("Refresh Data", use_container_width=True):
            page.refresh_devices()
            st.rerun()
        auto_refresh = st.checkbox("Auto-refresh (10s)", value=False)

    device_label = page.select_device()
    if device_label is None:
        return

    device_id = st.session_state["deviceList"][device_label]

    if auto_refresh:

        @st.fragment(run_every="10s")
        def _live_detection_fragment() -> None:
            page.display_detection(device_id)

        _live_detection_fragment()
    else:
        page.display_detection(device_id)


if __name__ == "__main__":
    main()
