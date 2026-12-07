import io
from pathlib import Path
import sys
import zipfile

import httpx
import pytest
from streamlit import auth_util, config as st_config
from streamlit.runtime.secrets import secrets_singleton

STREAMLIT_DIR = Path(__file__).resolve().parent.parent
if str(STREAMLIT_DIR) not in sys.path:
    sys.path.append(str(STREAMLIT_DIR))

from api_driver import (
    APIDriver,
    APIDriverError,
    extract_image_from_zip,
    parse_capture_timestamp,
)
from auth import is_user_authorized, validate_auth_configuration


def _valid_secrets_dict() -> dict:
    return {
        "auth": {
            "redirect_uri": "https://bins.compostsense.com/oauth2callback",
            "cookie_secret": "a" * 48,
            "client_id": "1234567890-example.apps.googleusercontent.com",
            "client_secret": "GOCSPX-example-secret-value",
            "server_metadata_url": "https://accounts.google.com/.well-known/openid-configuration",
        },
        "access_control": {
            "allowed_emails": ["researcher@oregonstate.edu"],
            "allowed_domains": [],
        },
    }


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, payload in entries.items():
            zf.writestr(name, payload)
    return buf.getvalue()


def test_validate_auth_configuration_accepts_valid_config():
    ok, reason = validate_auth_configuration(_valid_secrets_dict())
    assert ok is True
    assert reason == ""


def test_validate_auth_configuration_fails_closed_when_missing_or_empty():
    ok, _ = validate_auth_configuration({})
    assert ok is False

    missing_allowlist = _valid_secrets_dict()
    missing_allowlist["access_control"] = {"allowed_emails": [], "allowed_domains": []}
    ok, _ = validate_auth_configuration(missing_allowlist)
    assert ok is False

    short_cookie = _valid_secrets_dict()
    short_cookie["auth"]["cookie_secret"] = "too-short"
    ok, _ = validate_auth_configuration(short_cookie)
    assert ok is False

    placeholder = _valid_secrets_dict()
    placeholder["auth"]["client_id"] = "REPLACE_WITH_GOOGLE_OAUTH_CLIENT_ID"
    ok, _ = validate_auth_configuration(placeholder)
    assert ok is False


def test_is_user_authorized_enforces_verified_email_and_exact_allowlists():
    assert is_user_authorized(
        "Researcher@OregonState.edu",
        True,
        ["researcher@oregonstate.edu"],
        [],
    )
    # Unverified email must be rejected even if listed
    assert not is_user_authorized(
        "researcher@oregonstate.edu",
        False,
        ["researcher@oregonstate.edu"],
        [],
    )
    assert not is_user_authorized(
        "researcher@oregonstate.edu",
        None,
        ["researcher@oregonstate.edu"],
        [],
    )
    # Exact domain match allowed; lookalike suffix domain rejected
    assert is_user_authorized(
        "member@oregonstate.edu",
        True,
        [],
        ["oregonstate.edu"],
    )
    assert not is_user_authorized(
        "attacker@eviloregonstate.edu",
        True,
        [],
        ["oregonstate.edu"],
    )
    assert not is_user_authorized(
        "stranger@gmail.com",
        True,
        ["researcher@oregonstate.edu"],
        ["oregonstate.edu"],
    )


def test_streamlit_auth_util_accepts_single_provider_secrets_toml(tmp_path):
    secret_file = tmp_path / "secrets.toml"
    secret_file.write_text(
        '\n'.join(
            [
                "[auth]",
                'redirect_uri = "https://bins.compostsense.com/oauth2callback"',
                'cookie_secret = "' + ("x" * 48) + '"',
                'client_id = "123456-test.apps.googleusercontent.com"',
                'client_secret = "GOCSPX-test-secret"',
                'server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"',
                "",
                "[access_control]",
                'allowed_emails = ["researcher@oregonstate.edu"]',
                "allowed_domains = []",
            ]
        ),
        encoding="utf-8",
    )

    previous_files = st_config.get_option("secrets.files")
    st_config.set_option("secrets.files", [str(secret_file)])
    secrets_singleton._reset()
    try:
        auth_util.validate_auth_credentials("default")
        ok, reason = validate_auth_configuration(secrets_singleton.to_dict())
        assert ok is True, reason
    finally:
        st_config.set_option("secrets.files", previous_files)
        secrets_singleton._reset()


def test_api_driver_fails_fast_when_api_key_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("API_KEY", raising=False)
    empty_env = tmp_path / ".env"
    empty_env.write_text("", encoding="utf-8")

    with pytest.raises(RuntimeError, match="API_KEY"):
        APIDriver(api_key_file=str(empty_env), aliases_file=str(tmp_path / "missing.json"))


def test_extract_image_from_zip_in_memory_and_blocks_zip_slip_and_oversized():
    valid_zip = _make_zip({"colorImage_2026-01-02--03-04-05.jpg": b"jpeg-bytes"})
    assert (
        extract_image_from_zip(valid_zip, "colorImage_2026-01-02--03-04-05.jpg")
        == b"jpeg-bytes"
    )

    # Zip-Slip archive entry rejected
    evil_zip = _make_zip({"../evil.jpg": b"pwned"})
    with pytest.raises(APIDriverError, match="Unsafe archive entry"):
        extract_image_from_zip(evil_zip, "evil.jpg")

    # Oversized entry rejected
    big_zip = _make_zip({"colorImage_2026-01-02--03-04-05.jpg": b"A" * 1024})
    with pytest.raises(APIDriverError, match="maximum allowed size"):
        extract_image_from_zip(
            big_zip, "colorImage_2026-01-02--03-04-05.jpg", max_bytes=128
        )


def test_api_driver_handles_http_errors_and_reads_image_in_memory(tmp_path):
    api_env = tmp_path / ".env"
    api_env.write_text("API_KEY=fixture-streamlit-key\n", encoding="utf-8")
    aliases = tmp_path / "aliases.json"
    aliases.write_text('{"0000000000000001": "Lab Bin"}', encoding="utf-8")

    img_name = "colorImage_2026-01-02--03-04-05.jpg"
    zip_payload = _make_zip({img_name: b"\xff\xd8\xffok"})

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("token") == "fixture-streamlit-key"
        if request.url.path.endswith("/get_device_list"):
            return httpx.Response(200, json={"status": True, "devices": ["0000000000000001"]})
        if request.url.path.endswith("/get_image_info"):
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "colorImage": img_name,
                            "deviceID": "0000000000000001",
                            "weight_delta": 12.3,
                        }
                    ]
                },
            )
        if request.url.path.endswith("/get_images"):
            return httpx.Response(200, content=zip_payload)
        return httpx.Response(404)

    driver = APIDriver(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        api_key_file=str(api_env),
        aliases_file=str(aliases),
        base_url="http://fastapi/api",
    )

    devices = driver.get_device_list()
    assert devices == {"Lab Bin (0000000000000001)": "0000000000000001"}

    det = driver.get_detection("0000000000000001", 1)
    assert det is not None
    assert det["image_bytes"] == b"\xff\xd8\xffok"
    assert det["date"] == "2026-01-02 03:04:05 UTC"
    assert not Path("/tmp/archive").exists()

    # Non-200 HTTP response raises APIDriverError cleanly
    def failing_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"detail": "Internal Server Error"})

    failing_driver = APIDriver(
        client=httpx.Client(transport=httpx.MockTransport(failing_handler)),
        api_key_file=str(api_env),
        aliases_file=str(aliases),
        base_url="http://fastapi/api",
    )
    with pytest.raises(APIDriverError):
        failing_driver.get_device_list()


def test_parse_capture_timestamp_handles_valid_and_malformed_filenames():
    assert (
        parse_capture_timestamp("colorImage_2026-01-02--03-04-05.jpg")
        == "2026-01-02 03:04:05 UTC"
    )
    assert parse_capture_timestamp("weird_filename_without_date.png") == "Unknown timestamp"
    assert parse_capture_timestamp(None) == "Unknown timestamp"


def test_no_unsafe_html_or_leaked_creds_file():
    for fname in ("streamlit.py", "auth.py"):
        source = (STREAMLIT_DIR / fname).read_text(encoding="utf-8")
        assert "unsafe_allow_html" not in source
    assert not (STREAMLIT_DIR / ".streamlit" / "creds.yaml").exists()


def test_centered_login_card_renders_without_exception(tmp_path):
    from streamlit.testing.v1 import AppTest

    secret_file = tmp_path / "secrets.toml"
    secret_file.write_text(
        "\n".join(
            [
                "[auth]",
                'redirect_uri = "https://bins.compostsense.com/oauth2callback"',
                'cookie_secret = "' + ("x" * 48) + '"',
                'client_id = "123456-test.apps.googleusercontent.com"',
                'client_secret = "GOCSPX-test-secret"',
                'server_metadata_url = "https://accounts.google.com/.well-known/openid-configuration"',
                "",
                "[access_control]",
                'allowed_emails = ["researcher@oregonstate.edu"]',
                "allowed_domains = []",
            ]
        ),
        encoding="utf-8",
    )

    previous_files = st_config.get_option("secrets.files")
    st_config.set_option("secrets.files", [str(secret_file)])
    secrets_singleton._reset()
    try:
        at = AppTest.from_file(str(STREAMLIT_DIR / "streamlit.py"))
        at.run()
        assert not at.exception
        assert any(btn.label == "Sign in with Google" for btn in at.button)
        assert any(
            "Sign in with an authorized Google account" in md.value
            for md in at.markdown
        )
    finally:
        st_config.set_option("secrets.files", previous_files)
        secrets_singleton._reset()
