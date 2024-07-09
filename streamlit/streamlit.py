from streamlit_autorefresh import st_autorefresh

import streamlit as st
from src.core.database.db_driver import MongoDriver

PREVIEW_RESULTS_LIMIT = 15
# WARN: Hard-coded device ID
# Future update should include drop-down menu for device serial number
# Will require mapping to device IDs
DEVICE_ID = "c00ef8a4d3dda476"

st.set_page_config(layout="wide")
# Run the autorefresh about every 5000 milliseconds (5 seconds) and stop
# after it's been refreshed 100 times.
refresh_count = st_autorefresh(interval=5000, limit=1000000, key="fizzbuzzcounter")

st.write("## 🍕 OSU Food Detection Viewer Dev Test")

# TODO: Write db connector
db_conn = MongoDriver()
latest_detect = db_conn.get_last_detection(DEVICE_ID)


def get_img_path(detect: dict) -> str:
    if detect["segmentImage"] == "null.png":
        return latest_detect["colorImage"]
    return latest_detect["segmentImage"]


if latest_detect:
    # TODO: Parse latest_detect
    st.write("#### Latest Prediction:")
    col1, col2 = st.columns([2.3, 1], gap="medium")
    with col1:
        # INFO: Type warning here is not valid, if statement above protects type from bools
        st.image(get_img_path(latest_detect), use_column_width=True)
    with col2:
        st.write("### Detected Foods and Confidence:")
        st.write(
            f"Weight: {latest_detect['weight_delta']} \n Temperature: {latest_detect['temperature']} \n Humidity: {latest_detect['humidity']}"
        )
        # TODO: Write detections here as well
        # Need to map class IDs back to class names
        # May require loading YAML file from model
        # In future, model API should expose endpoint with JSON map of class IDs
