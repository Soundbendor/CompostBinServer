# Smart Compost Bin Streamlit Data Explorer

Internal researcher console hosted at `https://bins.aidanbeery.com` (`ghcr.io/soundbendor/compostsense_web`).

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
   - Select **Application type: Web application** and give it a name (e.g., `bins.aidanbeery.com`).
   - Add **Authorized JavaScript origins**:
     - `https://bins.aidanbeery.com`
     - `http://localhost:8501` *(optional, for local development)*
   - Add **Authorized redirect URIs**:
     - `https://bins.aidanbeery.com/oauth2callback`
     - `http://localhost:8501/oauth2callback` *(optional, for local development)*
   - Click **Create** and copy the **Client ID** and **Client Secret**.

## Production Secret Setup (`lxc-compost`)

The Streamlit container runs as non-root `uid=1000` (`gid=1000`), which maps to host `UID 2147001001` on `lxc-compost` and reads:

- `/code/.streamlit/secrets.toml` $\leftarrow$ `/mnt/holocron/compostsense/secrets/streamlit/secrets.toml`
- `/run/secrets/streamlitAPIKey` $\leftarrow$ `/mnt/holocron/compostsense/secrets/streamlit/.env`
- `/run/secrets/deviceAliases` $\leftarrow$ `/mnt/holocron/compostsense/secrets/streamlit/deviceAliases.json`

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

## Shelved Feature: Automated CV Segmentation Masks

Automated CV segmentation overlay (`segmentImage` / `segmentResults` / `/api/get_detections`) is currently shelved while the automated CV inference pipeline is offline. The viewer always displays the canonical `colorImage` captured by the bin. When the future CV pipeline (`FoodWasteDetect` or successor) is ready, store structured per-instance predictions (`label`, `waste_type`, `confidence`, `model_version`, and normalized polygon or COCO RLE masks) alongside raw `colorImage` so overlays can be toggled dynamically without mutating raw RGB media.
