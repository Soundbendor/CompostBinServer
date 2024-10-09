# WARN: Typechecking disable for this file because of upstream streamlit bugs
# type: ignore
import logging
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

        # The current page we are on for a given device
        if "currentDetection" not in st.session_state:
            st.session_state["currentDetection"] = 1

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

    def changed_selected_device(self):
        # The current page we are on for a given device should be reset when the device changes
        st.session_state["currentDetection"] = 1

    def select_device(self) -> str:
        if "deviceList" not in st.session_state:
            st.session_state["deviceList"] = self.api.get_device_list()
        if len(st.session_state["deviceList"]) > 0:
            return st.selectbox(
                "Device ID",
                st.session_state["deviceList"].keys(),
                on_change=self.changed_selected_device,
            )
        else:
            return "None"

    def go_back_one(self):
        st.session_state["currentDetection"] += 1

    def go_forward_one(self):
        if st.session_state["currentDetection"] > 1:
            st.session_state["currentDetection"] -= 1

    def display_detection(self, df: pd.DataFrame, device_id: str) -> None:
        # TODO: If the number of results for this given device ID is 0, do something to handle it.
        try:
            latest_detect = self.api.get_detection(
                device_id, st.session_state["currentDetection"]
            )
        except Exception as e:
            st.error(
                f"The following error occurred attemtping to retrieve detection: {e}"
            )
            latest_detect = None
        if latest_detect or latest_detect != None:
            st.write(f"#### Current Prediction: {latest_detect['date']}")
            st.button("Go Back One", type="primary", on_click=self.go_back_one)
            st.button("Go Forward One", type="primary", on_click=self.go_forward_one)

            col1, col2 = st.columns([2.3, 1], gap="medium")
            with col1:
                st.image(latest_detect["file_name"], use_column_width="auto")
            with col2:
                st.write("### Sensor Values:")

                # Format all the data as a pandas dataframe so we can make a table out of it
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
                        str(round(latest_detect["weight_delta"], 2)) + " g",
                        str(round(latest_detect["total_weight"], 2)) + " g",
                        str(round(latest_detect["temperature"], 2)) + " °C",
                        str(round(latest_detect["humidity"], 2)) + " %",
                        str(round(latest_detect["pressure"], 2)) + " kPa",
                        str(round(latest_detect["co2_eq"], 2)) + " ppm",
                        str(round(latest_detect["tvoc"], 2)) + " ppm",
                        latest_detect["transcription"],
                    ],
                }

                # Format and display the dataframe as a table, we have to use markdown to hide the index of the dataframe
                dataFrame = pd.DataFrame(data)
                st.markdown(
                    dataFrame.astype(str).style.hide(axis="index").to_html(),
                    unsafe_allow_html=True,
                )
                try:
                    if latest_detect["segmentResults"] != "null.txt":
                        detection_indices = self.api.get_detections(
                            latest_detect["deviceID"], latest_detect["segmentResults"]
                        )
                        st.write("### Detections:")
                        for det in detection_indices:
                            st.write(df.iloc[int(det)]["Food Item"])
                except KeyError as e:
                    logging.error(
                        "Error: Outdated image, failed to retrieve segmentation results"
                    )
        else:
            st.error(
                "Unable to load detection, likely tried to access an image that doesnt exist"
            )
            self.go_forward_one()


def main():
    # Build webpage object
    page = StreamlitPage()
    auth = page.run_auth_workflow()
    if auth:
        df = page.read_class_map()
        device_id = page.select_device()
        if device_id != "None":

            # Pull the actual device ID number from the map that may include aliases
            page.display_detection(df, st.session_state["deviceList"][device_id])


if __name__ == "__main__":
    main()
