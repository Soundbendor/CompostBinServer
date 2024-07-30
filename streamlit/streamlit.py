# WARN: Typechecking disable for this file because of upstream streamlit bugs
# type: ignore
from typing import Union

import pandas as pd
import streamlit_authenticator as stauth
import yaml
from streamlit_autorefresh import st_autorefresh
from yaml.loader import SafeLoader

import streamlit as st
from api_driver import APIDriver

PREVIEW_RESULTS_LIMIT = 15


class StreamlitPage:

    def __init__(self) -> None:
        st.set_page_config(layout="wide")
        # Enable autorefresh
        st_autorefresh(interval=5000, limit=1000000, key="fizzbuzzcounter")
        # Write page header
        st.write("## 🍕 OSU Food Detection Viewer")
        # Load credentials into memory
        self.creds = self._get_user_creds()
        # Open API connection
        self.api = APIDriver()

    def _get_user_creds(self) -> dict:
        with open("/run/secrets/streamlitCreds") as f:
            return yaml.load(f, Loader=SafeLoader)

    # Returns true if user successfully logs in
    def run_auth_workflow(self) -> Union[bool, None]:
        authenticator = stauth.Authenticate(
            self.creds["credentials"],
            self.creds["cookie"]["name"],
            self.creds["cookie"]["key"],
            self.creds["cookie"]["expiry_days"],
        )
        name, auth_status, username = authenticator.login()
        if auth_status:
            return auth_status
        elif auth_status is False:
            st.error("Username/Password is incorrect!")
        else:
            st.warning("Please enter your username and password.")

    # INFO: We want to avoid calling this until the user logs in to prevent data exfiltration attacks
    def read_class_map(self) -> pd.DataFrame:
        return pd.read_csv("food_waste_map.csv", index_col=0, encoding="latin1")

    def select_device(self) -> str:
        device_ids = self.api.get_device_list()
        return st.selectbox("Device ID", device_ids)

    def latest_detection(self, df: pd.DataFrame, device_id: str) -> None:
        # TODO: If the number of results for this given device ID is 0, do something to handle it.
        latest_detect = self.api.get_latest_detection(device_id)
        if latest_detect:
            st.write("#### Latest Prediction:")
            col1, col2 = st.columns([2.3, 1], gap="medium")
            with col1:
                st.image(latest_detect["file_name"], use_column_width="auto")
            with col2:
                st.write("### Sensor Values:")
                st.write(f"Item Weight: {latest_detect['weight_delta']:.2f}")
                st.write(f"Total Weight: {latest_detect['total_weight']:.2f}")
                st.write(f"Temperature: {latest_detect['temperature']:.2f}")
                st.write(f"Humidity: {latest_detect['humidity']:.2f}")
                st.write(f"Pressure: {latest_detect['pressure']:.2f}")
                st.write(f"Equivalent CO2: {latest_detect['co2_eq']:.2f}")
                st.write(f"tVOC: {latest_detect['tvoc']:.2f}")
                st.write(f"Transcription: {latest_detect['transcription']}")
                if latest_detect["segmentResults"] != "null.txt":
                    detection_indices = self.api.get_detections(
                        latest_detect["deviceID"], latest_detect["segmentResults"]
                    )
                    st.write("### Detections:")
                    for det in detection_indices:
                        st.write(df.iloc[int(det)]["Food Item"])


def main():
    # Build webpage object
    page = StreamlitPage()
    auth = page.run_auth_workflow()
    if auth:
        df = page.read_class_map()
        device_id = page.select_device()
        if device_id:
            page.latest_detection(df, device_id)


if __name__ == "__main__":
    main()
