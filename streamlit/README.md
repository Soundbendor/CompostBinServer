# Smart Compost Bin Streamlit Data Explorer

Internal researcher console hosted at `https://bins.compostsense.com` (`ghcr.io/soundbendor/compostsense_web`).

## Features & Views

The console provides a 3-tab multimodal explorer backed by FastAPI (`/api/fleet_summary`, `/api/get_image_info`, and `/api/media/{deviceID}/{file_name}`):

1. **Scan Explorer** (default):
   - Deep-linkable scan state (`?bin=<device_id>&scan=<color_image>`), filterable by trigger type (`Lid-Triggered`, `Scheduled`, or `All Scans`) and start date, with optional **Live Demo Follow (10s)** polling.
   - **Multimodal Visuals**: 3-Up Demo Grid (`RGB Color`, `Aligned Depth`, `Thermal IR`), full-width single-modality views, and a lazy-loaded interactive **3D Point Cloud (`.ply`)** viewer (parsed in memory via `ply_parser.py` and rendered with Plotly `Scatter3d`). Missing modalities (`404`) render gracefully without failing the view.
   - **Full Sensor Parity**: NAU7802 mass (`weight_delta`, `total_weight`), BME688 climate (`temperature` in °C/°F, `humidity`, `pressure`), BME688 BSEC air quality (`iaq` with Bosch 0–500 band, `co2_eq`, `tvoc`), mobile ground-truth annotations (`app_annotation`), raw scan metadata, and an in-memory **Download Scan Bundle (`.zip`)** export.
   - **Voice Audio (`.wav`) Never Stored or Served**: Speech audio is transcribed strictly in memory on the bin and never uploaded, stored, or served by the backend (`st.audio` is intentionally unused). The console displays only the on-device ASR or mobile-edited `transcription` text along with its `hasCustomTranscription` provenance.
2. **Bin Trends**: Longitudinal Plotly time-series charts for weight, climate, and gas/IAQ across up to 150 recent scans, plus a sortable scan log and CSV export.
3. **Fleet Overview**: Fleet-wide KPI summary, bin table with naming provenance and online/BME688 calibration status, and quick jump-to-bin navigation.

## OpenBalena Live Naming & Legacy Fallback

Bin display names use strict **OpenBalena-first precedence** resolved by FastAPI (`GET /api/fleet_summary`) and `models.BinSummary.from_api_dict`:

1. **`openbalena_live`** (Tier 1): Live OpenBalena device name matched via `balena_uuid` or the device's `RPI_SERIAL` tag (also supplies live `is_online` and `BME688_CALIBRATED_STATE` telemetry). Requires a read-only `BALENA_READ_API_KEY` configured in the server environment (`/mnt/holocron/compostsense/secrets/.env` on `lxc-compost`).
2. **`openbalena_enrolled`** (Tier 2): Cached OpenBalena device name stored in MongoDB `api_keys` during device enrollment when the live OpenBalena directory has no match or is unreachable.
3. **`legacy_alias`** (Tier 3 fallback): Consulted **only** when the server returns `name_source == "device_id"` (i.e., retired or pre-OpenBalena devices not registered in OpenBalena). Loaded from `/run/secrets/deviceAliases` (`deviceAliases.json`).
4. **`device_id`**: Raw Raspberry Pi CPU serial number when neither OpenBalena nor `deviceAliases.json` provides a name.

If FastAPI has not yet been upgraded to expose `/api/fleet_summary`, `APIDriver.get_fleet_summary()` transparently falls back to `GET /api/get_device_list` with `name_source="device_id"`.

## Authentication & Access Control

The console uses **Streamlit Native OIDC (`st.login` / `st.user` / `st.logout`)** backed by **Google OAuth 2.0 / OIDC** and a **fail-closed email/domain allowlist** in `secrets.toml`.

- Session cookies are managed by Streamlit's Tornado HTTP server (`HttpOnly; Secure; SameSite=Lax`) rather than client-side JavaScript.
- Every signed-in Google account must have `email_verified = true` and match `[access_control].allowed_emails` or `[access_control].allowed_domains`. If both lists are empty or `[auth]` is incomplete, access is denied.
- Never commit `secrets.toml`, `.env`, or `deviceAliases.json` to Git. Use `secrets.toml.example` and `deviceAliases.example.json` as templates.

## Google Cloud Project Configuration (One-Time Setup)

1. **Create or select a Google Cloud project** at [Google Cloud Console](https://console.cloud.google.com/).
2. **Configure Google Auth Platform (OAuth Consent Screen)**:
   - Open **APIs & Services -> OAuth consent screen** (or **Google Auth Platform -> Branding / Audience**).
   - Set **App name** (e.g., `OSU Smart Compost Console`), **User support email**, and **Developer contact email**.
   - Choose **Audience**:
     - **Internal** if all researchers use Google Workspace accounts within the same organization, **or**
     - **External**: keep in **Testing** (and add researcher emails under **Test users**, up to 100) or **Publish to Production** (no Google app verification is needed for basic non-sensitive `openid`, `email`, `profile` scopes, and our server-side `[access_control]` allowlist still blocks all unauthorized accounts).
   - Under **Data Access / Scopes**, only the default OIDC scopes (`openid`, `email`, `profile`) are needed.
3. **Create an OAuth 2.0 Web Client**:
   - Open **Google Auth Platform -> Clients -> Create client** (or **APIs & Services -> Credentials -> Create Credentials -> OAuth client ID**).
   - Select **Application type: Web application** and give it a name (e.g., `bins.compostsense.com`).
   - Add **Authorized JavaScript origins**:
     - `https://bins.compostsense.com`
     - `http://localhost:8501` *(optional, for local development)*
   - Add **Authorized redirect URIs**:
     - `https://bins.compostsense.com/oauth2callback`
     - `http://localhost:8501/oauth2callback` *(optional, for local development)*
   - Click **Create** and copy the **Client ID** and **Client Secret**.

## Production Secret Setup (`lxc-compost`)

The Streamlit container runs as non-root `uid=1000` (`gid=1000`), which maps to host `UID 2147001001` on `lxc-compost` and reads:

- `/code/.streamlit/secrets.toml` $\leftarrow$ `/mnt/holocron/compostsense/secrets/streamlit/secrets.toml`
- `/run/secrets/streamlitAPIKey` $\leftarrow$ `/mnt/holocron/compostsense/secrets/streamlit/.env`
- `/run/secrets/deviceAliases` $\leftarrow$ `/mnt/holocron/compostsense/secrets/streamlit/deviceAliases.json`

FastAPI reads `BALENA_READ_API_KEY` from `/mnt/holocron/compostsense/secrets/.env` to populate live OpenBalena device names, online status, and BME688 calibration tags for `/api/fleet_summary`.

On `lxc-compost`:

```bash
# 1. Generate a strong random cookie_secret
python3 -c 'import secrets; print(secrets.token_urlsafe(48))'

# 2. Create /mnt/holocron/compostsense/secrets/streamlit/secrets.toml from secrets.toml.example
#    and fill in client_id, client_secret, cookie_secret, and allowed_emails.

# 3. Ensure uid=1000 (container streamlit user) can read the mounted secret files
chown root:1000 \
  /mnt/holocron/compostsense/secrets/streamlit/secrets.toml \
  /mnt/holocron/compostsense/secrets/streamlit/.env \
  /mnt/holocron/compostsense/secrets/streamlit/deviceAliases.json
chmod 640 \
  /mnt/holocron/compostsense/secrets/streamlit/secrets.toml \
  /mnt/holocron/compostsense/secrets/streamlit/.env \
  /mnt/holocron/compostsense/secrets/streamlit/deviceAliases.json

# 4. Remove the retired legacy creds.yaml once cutover is verified
rm -f /mnt/holocron/compostsense/secrets/streamlit/creds.yaml
```

## Local Development

```bash
cp streamlit/secrets.toml.example streamlit/.streamlit/secrets.toml
# Edit redirect_uri to http://localhost:8501/oauth2callback and fill in credentials
cp streamlit/deviceAliases.example.json streamlit/deviceAliases.json

STREAMLIT_API_KEY_FILE=streamlit/.env \
DEVICE_ALIASES_FILE=streamlit/deviceAliases.json \
FASTAPI_BASE_URL=http://localhost:8001/api \
streamlit run streamlit/streamlit.py
```

## Running Tests

```bash
pytest -v streamlit/tests/
```

## Shelved Feature: Automated CV Segmentation Masks (`views/overlays.py`)

Automated CV segmentation overlay (`segmentImage` / `segmentResults` / `/api/get_detections`) is currently shelved while the external CV inference service is offline. The viewer always displays the canonical `colorImage` captured by the bin, and `views/overlays.py` exposes the reserved integration seam:

- **`ENABLE_CV_SEGMENTATION = False`**: Feature flag keeping overlay compositing disabled until the successor CV pipeline (`FoodWasteDetect`) is deployed.
- **`SegmentationMask` dataclass**: Typed per-instance prediction contract (`label`, `waste_type`, `confidence`, `model_version`, plus normalized polygon coordinates or COCO RLE mask payloads) stored independently from raw `colorImage` media.
- **`render_segmentation_overlay(...)`**: Currently a no-op returning the untouched raw image; once enabled, it will dynamically composite vector/RLE masks on top of `colorImage` without mutating captured RGB data or relying on pre-baked `segmentImage_*.jpg` files.
