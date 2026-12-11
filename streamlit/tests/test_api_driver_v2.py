import io
import json
from pathlib import Path
import sys
import zipfile

import httpx
import pytest

STREAMLIT_DIR = Path(__file__).resolve().parent.parent
if str(STREAMLIT_DIR) not in sys.path:
    sys.path.append(str(STREAMLIT_DIR))

from api_driver import APIDriver, APIDriverError, MAX_MEDIA_BYTES
from models import BinSummary, ScanPage, ScanRecord


def _make_driver(
    tmp_path: Path,
    handler,
    aliases: dict[str, str] | None = None,
) -> APIDriver:
    api_env = tmp_path / ".env"
    api_env.write_text("API_KEY=fixture-streamlit-key\n", encoding="utf-8")
    aliases_file = tmp_path / "aliases.json"
    aliases_file.write_text(json.dumps(aliases or {}), encoding="utf-8")
    return APIDriver(
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        api_key_file=str(api_env),
        aliases_file=str(aliases_file),
        base_url="http://fastapi/api",
    )


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, payload in entries.items():
            zf.writestr(name, payload)
    return buf.getvalue()


def test_get_fleet_summary_applies_openbalena_first_and_legacy_fallback(tmp_path):
    aliases = {
        "serial-live": "Stale Alias Should Be Ignored",
        "serial-legacy": "Legacy Kitchen Bin",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("token") == "fixture-streamlit-key"
        assert request.url.path == "/api/fleet_summary"
        return httpx.Response(
            200,
            json={
                "status": True,
                "devices": [
                    {
                        "deviceID": "serial-live",
                        "display_name": "balena-bin-01",
                        "name_source": "openbalena_live",
                        "balena_uuid": "uuid-01",
                        "is_online": True,
                        "bme688_state": "CALIBRATED",
                        "scan_count": 25,
                        "latest_scan_at": "2026-06-01T12:00:00Z",
                    },
                    {
                        "deviceID": "serial-legacy",
                        "display_name": None,
                        "name_source": "device_id",
                        "scan_count": 4,
                    },
                    {
                        "deviceID": "serial-raw",
                        "display_name": None,
                        "name_source": "device_id",
                        "scan_count": 2,
                    },
                ],
            },
        )

    driver = _make_driver(tmp_path, handler, aliases=aliases)
    fleet = driver.get_fleet_summary()
    assert len(fleet) == 3
    assert all(isinstance(b, BinSummary) for b in fleet)

    assert fleet[0].display_name == "balena-bin-01"
    assert fleet[0].name_source == "openbalena_live"
    assert fleet[0].is_online is True

    assert fleet[1].display_name == "Legacy Kitchen Bin"
    assert fleet[1].name_source == "legacy_alias"

    assert fleet[2].display_name == "serial-raw"
    assert fleet[2].name_source == "device_id"


@pytest.mark.parametrize("status_code", [404, 405])
def test_get_fleet_summary_falls_back_to_get_device_list(tmp_path, status_code):
    aliases = {"dev-1": "Fallback Bin"}
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/api/fleet_summary":
            return httpx.Response(status_code, json={"detail": "Not Found"})
        if request.url.path == "/api/get_device_list":
            return httpx.Response(200, json={"status": True, "devices": ["dev-1", "dev-2"]})
        return httpx.Response(500)

    driver = _make_driver(tmp_path, handler, aliases=aliases)
    fleet = driver.get_fleet_summary()
    assert calls == ["/api/fleet_summary", "/api/get_device_list"]
    assert [(b.device_id, b.display_name, b.name_source) for b in fleet] == [
        ("dev-1", "Fallback Bin", "legacy_alias"),
        ("dev-2", "dev-2", "device_id"),
    ]


def test_get_fleet_summary_raises_on_server_error(tmp_path):
    driver = _make_driver(
        tmp_path,
        lambda req: httpx.Response(500, json={"detail": "boom"}),
    )
    with pytest.raises(APIDriverError, match="fleet summary"):
        driver.get_fleet_summary()


def test_get_scan_page_parses_parity_fields_and_pagination(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/get_image_info"
        assert request.url.params["deviceID"] == "dev-001"
        assert request.url.params["page"] == "2"
        assert request.url.params["size"] == "10"
        assert request.url.params["after_date"] == "2026-01-01"
        assert request.url.params["after_time"] == "06:00:00"
        return httpx.Response(
            200,
            json={
                "items": [
                    {
                        "deviceID": "dev-001",
                        "colorImage": "colorImage_2026-05-01--10-20-30.jpg",
                        "depthImage": "depthImage_2026-05-01--10-20-30.png",
                        "heatmapImage": "heatmapImage_2026-05-01--10-20-30.png",
                        "topologyMap": "topologyMap_2026-05-01--10-20-30.ply",
                        "voiceRecording": "voiceRecording_2026-05-01--10-20-30.wav",
                        "weight_delta": 55.0,
                        "total_weight": 550.0,
                        "temperature": 22.0,
                        "humidity": 48.0,
                        "pressure": 101.1,
                        "iaq": 45.0,
                        "co2_eq": 490.0,
                        "tvoc": 0.25,
                        "transcription": "orange peels",
                        "hasCustomTranscription": False,
                        "userTrigger": True,
                        "createdAt": "2026-05-01T10:21:00Z",
                        "lastModified": "2026-05-01T10:21:00Z",
                        "annotated": False,
                        "app_annotation": [],
                        "balena_uuid": "uuid-001",
                    }
                ],
                "total": 25,
                "page": 2,
                "size": 10,
            },
        )

    driver = _make_driver(tmp_path, handler)
    page = driver.get_scan_page(
        "dev-001",
        page=2,
        size=10,
        after_date="2026-01-01",
        after_time="06:00:00",
    )
    assert isinstance(page, ScanPage)
    assert page.total == 25
    assert page.page == 2
    assert page.size == 10
    assert page.pages == 3  # computed ceil(25 / 10)
    assert len(page.items) == 1
    scan = page.items[0]
    assert isinstance(scan, ScanRecord)
    assert scan.depth_image == "depthImage_2026-05-01--10-20-30.png"
    assert scan.topology_map == "topologyMap_2026-05-01--10-20-30.ply"
    assert scan.balena_uuid == "uuid-001"


def test_get_media_bytes_handles_200_404_405_fallback_oversize_and_traversal(tmp_path):
    zip_fallback = _make_zip({"depthImage_2026-05-01--10-20-30.png": b"\x89PNG-ok"})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/media/dev-001/colorImage_2026-05-01--10-20-30.jpg":
            return httpx.Response(200, content=b"\xff\xd8\xffrgb")
        if request.url.path == "/api/media/dev-001/heatmapImage_2026-05-01--10-20-30.png":
            return httpx.Response(404, json={"detail": "Not found"})
        if request.url.path == "/api/media/dev-001/depthImage_2026-05-01--10-20-30.png":
            return httpx.Response(405, json={"detail": "Method Not Allowed"})
        if request.url.path == "/api/get_images":
            return httpx.Response(200, content=zip_fallback)
        if request.url.path == "/api/media/dev-001/huge.ply":
            return httpx.Response(200, content=b"X" * 2048)
        return httpx.Response(500)

    driver = _make_driver(tmp_path, handler)

    assert (
        driver.get_media_bytes("dev-001", "colorImage_2026-05-01--10-20-30.jpg")
        == b"\xff\xd8\xffrgb"
    )
    assert driver.get_media_bytes("dev-001", "heatmapImage_2026-05-01--10-20-30.png") is None
    assert (
        driver.get_media_bytes("dev-001", "depthImage_2026-05-01--10-20-30.png")
        == b"\x89PNG-ok"
    )

    with pytest.raises(APIDriverError, match="maximum allowed size"):
        driver.get_media_bytes("dev-001", "huge.ply", max_bytes=512)

    for bad_name in ("../secret.txt", "sub/dir.jpg", "..\\evil.jpg", "bad\x00.jpg", ""):
        with pytest.raises(APIDriverError, match="Invalid media filename"):
            driver.get_media_bytes("dev-001", bad_name)

    for bad_dev in ("../other", "dev/01", "..", ""):
        with pytest.raises(APIDriverError, match="Invalid device ID"):
            driver.get_media_bytes(bad_dev, "colorImage_2026-05-01--10-20-30.jpg")


def test_build_scan_bundle_zip_skips_404_and_omits_wav_audio(tmp_path):
    requested_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_paths.append(request.url.path)
        if request.url.path.endswith("/colorImage_2026-05-01--10-20-30.jpg"):
            return httpx.Response(200, content=b"rgb-bytes")
        if request.url.path.endswith("/depthImage_2026-05-01--10-20-30.png"):
            return httpx.Response(404)
        if request.url.path.endswith("/heatmapImage_2026-05-01--10-20-30.png"):
            return httpx.Response(200, content=b"thermal-bytes")
        if request.url.path.endswith("/topologyMap_2026-05-01--10-20-30.ply"):
            return httpx.Response(200, content=b"ply-bytes")
        return httpx.Response(500)

    driver = _make_driver(tmp_path, handler)
    scan = ScanRecord.from_api_dict(
        {
            "deviceID": "dev-001",
            "colorImage": "colorImage_2026-05-01--10-20-30.jpg",
            "depthImage": "depthImage_2026-05-01--10-20-30.png",
            "heatmapImage": "heatmapImage_2026-05-01--10-20-30.png",
            "topologyMap": "topologyMap_2026-05-01--10-20-30.ply",
            "voiceRecording": "voiceRecording_2026-05-01--10-20-30.wav",
            "transcription": "apple scraps",
            "weight_delta": 12.0,
        }
    )

    bundle = driver.build_scan_bundle_zip("dev-001", scan)

    # Audio .wav must NEVER be fetched or bundled
    assert not any(p.endswith(".wav") for p in requested_paths)
    assert not Path("/tmp/archive").exists()

    with zipfile.ZipFile(io.BytesIO(bundle), "r") as zf:
        names = set(zf.namelist())
        assert names == {
            "colorImage_2026-05-01--10-20-30.jpg",
            "heatmapImage_2026-05-01--10-20-30.png",
            "topologyMap_2026-05-01--10-20-30.ply",
            "scan_metadata.json",
        }
        assert zf.read("colorImage_2026-05-01--10-20-30.jpg") == b"rgb-bytes"
        assert zf.read("heatmapImage_2026-05-01--10-20-30.png") == b"thermal-bytes"
        assert zf.read("topologyMap_2026-05-01--10-20-30.ply") == b"ply-bytes"
        meta = json.loads(zf.read("scan_metadata.json").decode("utf-8"))
        assert meta["transcription"] == "apple scraps"
        assert "voiceRecording" not in meta
        assert "depthImage_2026-05-01--10-20-30.png" not in meta["bundle_included_files"]


def test_core_modules_enforce_security_and_no_audio_invariants():
    assert MAX_MEDIA_BYTES == 25 * 1024 * 1024
    for fname in ("models.py", "ply_parser.py", "api_driver.py"):
        src = (STREAMLIT_DIR / fname).read_text(encoding="utf-8")
        assert "unsafe_allow_html" not in src
        assert "st.audio" not in src
        assert "/tmp/archive" not in src
