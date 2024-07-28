import io
import logging
import os
import zipfile

import httpx
import pandas as pd
import streamlit_authenticator as stauth
import yaml
from dotenv import load_dotenv
from httpx import HTTPError
from streamlit_autorefresh import st_autorefresh
from yaml.loader import SafeLoader

import streamlit as st
from api.routes.get_device_list import get_device_list

PREVIEW_RESULTS_LIMIT = 15
BASE_URL = "http://sb-binsight.dri.oregonstate.edu:30080/api"

st.set_page_config(layout="wide")
# Run the autorefresh about every 5000 milliseconds (5 seconds) and stop
# after it's been refreshed 100 times.
refresh_count = st_autorefresh(interval=5000, limit=1000000, key="fizzbuzzcounter")

st.write("## 🍕 OSU Food Detection Viewer")

load_dotenv("/run/secrets/streamlitAPIKey")
API_KEY = os.getenv("API_KEY")

client = httpx.Client()


def get_user_creds() -> dict:
    with open("/run/secrets/streamlitCreds") as f:
        return yaml.load(f, Loader=SafeLoader)


def get_image_info(device_id: str, client: httpx.Client) -> dict:
    endpoint = f"{BASE_URL}/get_image_info"
    header = {"token": API_KEY}
    params = {
        "deviceID": device_id,
        "after_date": "2023-01-01",
        "after_time": "00:00:00",
        "page": 1,
        "size": 1,
    }
    try:
        response = client.get(endpoint, params=params, headers=header)
        return response.json()
    except Exception as e:
        logging.error(f"Exception on endpoint {endpoint}: {e}")
        raise HTTPError("Failed to retrieve image info from API")


def get_image(device_id: str, img_name: str) -> str:
    endpoint = f"{BASE_URL}/get_images"
    header = {"token": API_KEY}
    params = {"deviceID": device_id}
    try:
        img_res = client.post(
            endpoint,
            params=params,
            headers=header,
            json=[img_name],
        )
        img_bin = io.BytesIO(img_res.content)
        img_path = f"/tmp/archive/{img_name}"
        extract_zip(img_bin)
        return img_path
    except Exception as e:
        logging.error(f"Exception on endpoint {endpoint}: {e}")
        raise HTTPError("Failure to retrieve images from API")


def extract_zip(img_b: io.BytesIO) -> None:
    z = zipfile.ZipFile(img_b)
    z.extractall("/tmp/archive")


def get_latest_detection(device_id: str) -> dict:
    client = httpx.Client()
    img_info = get_image_info(device_id, client)["items"][0]
    file_name = get_img_path(img_info)
    img_path = get_image(device_id, file_name)
    img_info["file_name"] = img_path
    return img_info


def get_img_path(detect: dict) -> str:
    try:
        return os.path.basename(detect["segmentImage"])
        return os.path.basename(detect["segmentImage"])
    except KeyError:
        return detect["colorImage"]


creds = get_user_creds()
authenticator = stauth.Authenticate(
    creds["credentials"],
    creds["cookie"]["name"],
    creds["cookie"]["key"],
    creds["cookie"]["expiry_days"],
)

name, auth_status, username = authenticator.login()

if auth_status:
    df = pd.read_csv("food_waste_map.csv", index_col=0, encoding="latin1")

    endpoint = f"{BASE_URL}/get_device_list"
    headers = {"token": API_KEY}
    device_ids = client.get(endpoint, headers=headers).json()["devices"]
    device_id = st.selectbox("Device ID", device_ids)

    if device_id:
        latest_detect = get_latest_detection(device_id)
        if latest_detect:
            st.write("#### Latest Prediction:")
            col1, col2 = st.columns([2.3, 1], gap="medium")
            with col1:
                # INFO: Type warning here is not valid, if statement above protects type from bools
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
                    endpoint = f"{BASE_URL}/get_detections"
                    header = {"token": API_KEY}
                    params = {
                        "device_id": latest_detect["deviceID"],
                        "file_name": latest_detect["segmentResults"],
                    }
                    detection_indices = client.get(
                        endpoint, headers=header, params=params
                    ).json()
                    st.write("### Detections:")
                    for det in detection_indices["detections"]:
                        st.write(df.iloc[int(det)]["Food Item"])

elif auth_status is False:
    st.error("Username/Password is incorrect!")
else:
    st.warning("Please enter your username and password.")
