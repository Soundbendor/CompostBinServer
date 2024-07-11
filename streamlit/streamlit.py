import io
import logging
import os
import zipfile

import httpx
from dotenv import load_dotenv
from streamlit_autorefresh import st_autorefresh

import streamlit as st

PREVIEW_RESULTS_LIMIT = 15
# WARN: Hard-coded device ID
# Future update should include drop-down menu for device serial number
# Will require mapping to device IDs
DEVICE_ID = "c00ef8a4d3dda476"
BASE_URL = "http://sb-binsight.dri.oregonstate.edu:30080/api"

st.set_page_config(layout="wide")
# Run the autorefresh about every 5000 milliseconds (5 seconds) and stop
# after it's been refreshed 100 times.
refresh_count = st_autorefresh(interval=5000, limit=1000000, key="fizzbuzzcounter")

st.write("## 🍕 OSU Food Detection Viewer Dev Test")

# TODO: Read API key from secrets file
load_dotenv(".env")
API_KEY = os.getenv("API_KEY")
logging.info(f"BAD DEBUG: {API_KEY}")


def get_latest_detection() -> dict:
    # TODO: Protect this in some kind of try-except
    # WARN: Bad request here

    header = {"token": API_KEY}
    endpoint = f"{BASE_URL}/get_image_info"
    params = {
        "deviceID": DEVICE_ID,
        "after_date": "2023-01-01",
        "after_time": "00:00:00",
        "page": 1,
        "size": 1,
    }
    # TODO: Can this be initialized somewhere else?
    client = httpx.Client()
    try:
        img_info = client.get(endpoint, params=params, headers=header)
        # INFO: Expecting a field like img_info[0]['colorImage']
        img_name = img_info.content[0]["colorImage"]
        img_zip = requests.post(
            f"{BASE_URL}/get_images",
            params={
                "deviceID": DEVICE_ID,
                "image_names": [img_name],
            },
        )
        # INFO: img_zip is raw binary data
        z = zipfile.ZipFile(io.BytesIO(img_zip.content))
        # TODO: This temp directory should get deleted at some interval
        # Probably just every time this endpoint gets hit
        z.extractall(f"/tmp/archive/{img_name}")
        # INFO: We're hoping here that content[0] is a dict of all the different properties
        return img_info.content[0]
    except Exception as e:
        logging.error(f"Exception while retrieving image info: {e}")
        # TODO: what from here?
        return None


def get_img_path(detect: dict) -> str:
    if detect["segmentImage"] == "null.png":
        return latest_detect["colorImage"]
    return latest_detect["segmentImage"]


latest_detect = get_latest_detection()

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
