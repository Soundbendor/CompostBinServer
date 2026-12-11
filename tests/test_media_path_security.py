import io
import json
import zipfile

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from starlette.datastructures import Secret

from src.api.routes import get_detections, get_images
from src.core import config, security


@pytest.fixture
def media_harness(tmp_path, monkeypatch):
    storage_dir = tmp_path / "data"
    device_dir = storage_dir / "fixture-device-0001"
    device_dir.mkdir(parents=True)

    (device_dir / "colorImage_2026-01-02--03-04-05.jpg").write_bytes(b"\xff\xd8\xffdemo-jpg")
    (device_dir / "downsampledAudio_2026-01-02--03-04-05.wav").write_bytes(b"RIFFdemo-wav")
    nested = json.dumps({"apple": {"confidence": 0.94}})
    (device_dir / "labels_2026-01-02--03-04-05.json").write_text(
        json.dumps(nested), encoding="utf-8"
    )
    (device_dir / "bad_labels.json").write_text("{not-valid-json", encoding="utf-8")

    # Outside-storage secret file to prove traversal cannot read it
    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("TOP_SECRET_VALUE", encoding="utf-8")

    monkeypatch.setattr(get_images, "STORAGE_DIR", str(storage_dir))
    monkeypatch.setattr(get_detections, "STORAGE_DIR", str(storage_dir))
    monkeypatch.setattr(config, "DEVICE_API_KEYS", Secret("fixture-streamlit-key"))
    security.set_auth_db(None)
    security.invalidate_key_cache()

    app = FastAPI()
    app.include_router(get_images.router, prefix="/api")
    app.include_router(get_detections.router, prefix="/api")

    return TestClient(app), {"token": "fixture-streamlit-key"}


@pytest.mark.parametrize(
    "device_id,file_name",
    [
        ("../", "secret.txt"),
        ("fixture-device-0001", "../../secret.txt"),
        ("fixture-device-0001", "../secret.txt"),
        ("fixture-device-0001", "sub/colorImage.jpg"),
        ("fixture-device-0001", r"sub\colorImage.jpg"),
        ("bad/device", "colorImage_2026-01-02--03-04-05.jpg"),
        ("..device", "colorImage_2026-01-02--03-04-05.jpg"),
        ("fixture-device-0001", "evil\x00.jpg"),
    ],
)
def test_get_images_rejects_path_traversal(media_harness, device_id, file_name):
    client, headers = media_harness
    resp = client.post(
        "/api/get_images",
        params={"deviceID": device_id},
        headers=headers,
        json=[file_name],
    )
    assert resp.status_code == 400


def test_get_images_bounds_request_size(media_harness):
    client, headers = media_harness
    empty_resp = client.post(
        "/api/get_images",
        params={"deviceID": "fixture-device-0001"},
        headers=headers,
        json=[],
    )
    assert empty_resp.status_code == 400

    too_many_resp = client.post(
        "/api/get_images",
        params={"deviceID": "fixture-device-0001"},
        headers=headers,
        json=[f"img_{i}.jpg" for i in range(get_images.MAX_IMAGES_PER_REQUEST + 1)],
    )
    assert too_many_resp.status_code == 400


def test_get_images_returns_404_when_file_missing(media_harness):
    client, headers = media_harness
    resp = client.post(
        "/api/get_images",
        params={"deviceID": "fixture-device-0001"},
        headers=headers,
        json=["colorImage_2026-01-02--99-99-99.jpg"],
    )
    assert resp.status_code == 404


def test_get_images_blocks_audio_files_even_when_present(media_harness):
    client, headers = media_harness
    for audio_name in (
        "downsampledAudio_2026-01-02--03-04-05.wav",
        "missing_audio.wav",
    ):
        resp = client.post(
            "/api/get_images",
            params={"deviceID": "fixture-device-0001"},
            headers=headers,
            json=[audio_name],
        )
        assert resp.status_code == 400
        assert b"RIFFdemo-wav" not in resp.content


def test_get_images_returns_valid_zip_for_safe_filename(media_harness):
    client, headers = media_harness
    resp = client.post(
        "/api/get_images",
        params={"deviceID": "fixture-device-0001"},
        headers=headers,
        json=["colorImage_2026-01-02--03-04-05.jpg"],
    )
    assert resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(resp.content), "r") as zf:
        assert zf.namelist() == ["colorImage_2026-01-02--03-04-05.jpg"]
        assert zf.read("colorImage_2026-01-02--03-04-05.jpg") == b"\xff\xd8\xffdemo-jpg"


def test_get_detections_rejects_traversal_and_handles_missing_or_valid(media_harness):
    client, headers = media_harness

    traversal = client.get(
        "/api/get_detections",
        params={"device_id": "fixture-device-0001", "file_name": "../../secret.txt"},
        headers=headers,
    )
    assert traversal.status_code == 400

    missing = client.get(
        "/api/get_detections",
        params={"device_id": "fixture-device-0001", "file_name": "labels_missing.json"},
        headers=headers,
    )
    assert missing.status_code == 404

    malformed = client.get(
        "/api/get_detections",
        params={"device_id": "fixture-device-0001", "file_name": "bad_labels.json"},
        headers=headers,
    )
    assert malformed.status_code == 422

    ok = client.get(
        "/api/get_detections",
        params={
            "device_id": "fixture-device-0001",
            "file_name": "labels_2026-01-02--03-04-05.json",
        },
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.json() == {"status": True, "detections": [["apple", 0.94]]}
