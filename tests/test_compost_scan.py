import asyncio
import importlib
import importlib.util
import io
import json
import sys
from types import ModuleType, SimpleNamespace

from fastapi import BackgroundTasks, FastAPI, UploadFile
from fastapi._compat import ModelField
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pydantic.fields import FieldInfo
import pytest
from starlette.datastructures import Secret

from src.core import config, security
from src.core.database.db_driver import MongoDriver
from src.models.compost_scan import CompostScan

_HAS_AIOFILES = importlib.util.find_spec("aiofiles") is not None
_HAS_MULTIPART = (
    importlib.util.find_spec("multipart") is not None
    or importlib.util.find_spec("python_multipart") is not None
)


class FakeCollection:
    def __init__(self):
        self.docs = []

    def insert_one(self, doc):
        self.docs.append(dict(doc))
        return SimpleNamespace(acknowledged=True)


class FakeDatabase:
    def __init__(self):
        self.collections = {}

    def __getitem__(self, name):
        if name not in self.collections:
            self.collections[name] = FakeCollection()
        return self.collections[name]


class FakeMongoClient:
    def __init__(self):
        self.databases = {}

    def __getitem__(self, name):
        if name not in self.databases:
            self.databases[name] = FakeDatabase()
        return self.databases[name]


def _make_scan_payload(**overrides):
    payload = {
        "colorImage": "colorImage_2026-01-02--03-04-05.jpg",
        "depthImage": "depthImage_2026-01-02--03-04-05.jpg",
        "heatmapImage": "heatmap_2026-01-02--03-04-05.jpg",
        "topologyMap": "depth_2026-01-02--03-04-05.ply",
        "total_weight": 1250.5,
        "weight_delta": 42.25,
        "temperature": 24.5,
        "pressure": 101.325,
        "humidity": 48.5,
        "iaq": 37.0,
        "co2_eq": 612.0,
        "tvoc": 0.42,
        "transcription": "fixture food description",
        "deviceID": "fixture-device-0001",
        "commitID": None,
        "balena_uuid": "0123456789abcdef0123456789abcdef",
    }
    payload.update(overrides)
    return payload


def _load_compost_scan_route_module(monkeypatch):
    if not _HAS_AIOFILES:
        stub = ModuleType("aiofiles")

        class _AsyncFile:
            def __init__(self, path, mode):
                self._path = path
                self._mode = mode
                self._handle = None

            async def __aenter__(self):
                self._handle = open(self._path, self._mode)
                return self

            async def __aexit__(self, exc_type, exc, tb):
                if self._handle is not None:
                    self._handle.close()
                return False

            async def write(self, data):
                return self._handle.write(data)

        stub.open = lambda path, mode="r": _AsyncFile(path, mode)
        monkeypatch.setitem(sys.modules, "aiofiles", stub)

    if not _HAS_MULTIPART:
        multipart_stub = ModuleType("multipart")
        multipart_stub.__version__ = "0.0.9"
        multipart_sub = ModuleType("multipart.multipart")
        multipart_sub.parse_options_header = lambda value: (b"", {})
        monkeypatch.setitem(sys.modules, "multipart", multipart_stub)
        monkeypatch.setitem(sys.modules, "multipart.multipart", multipart_sub)

    sys.modules.pop("src.api.routes.compost_scan", None)
    return importlib.import_module("src.api.routes.compost_scan")


def test_compost_scan_accepts_payload_without_user_trigger_or_voice_recording():
    payload = _make_scan_payload()
    assert "userTrigger" not in CompostScan.model_fields
    assert "voiceRecording" not in CompostScan.model_fields

    from_dict = CompostScan.model_validate(payload)
    from_json = CompostScan.model_validate(json.dumps(payload))

    assert from_dict == from_json
    dumped = from_json.model_dump(mode="json")
    assert dumped["deviceID"] == "fixture-device-0001"
    assert dumped["transcription"] == "fixture food description"
    assert dumped["commitID"] is None
    assert dumped["balena_uuid"] == payload["balena_uuid"]
    assert "userTrigger" not in dumped
    assert "voiceRecording" not in dumped


@pytest.mark.parametrize(
    "legacy_extras",
    [
        {"userTrigger": True},
        {"userTrigger": False},
        {"voiceRecording": "downsampledAudio_2026-01-02--03-04-05.wav"},
        {
            "userTrigger": True,
            "voiceRecording": "downsampledAudio_2026-01-02--03-04-05.wav",
        },
    ],
)
def test_compost_scan_ignores_legacy_user_trigger_and_voice_recording_from_older_firmware(
    legacy_extras,
):
    payload = _make_scan_payload(**legacy_extras)
    parsed = CompostScan.model_validate(json.dumps(payload))
    dumped = parsed.model_dump(mode="json")

    assert dumped["colorImage"] == payload["colorImage"]
    assert dumped["deviceID"] == payload["deviceID"]
    assert "userTrigger" not in dumped
    assert "voiceRecording" not in dumped


@pytest.mark.parametrize(
    "field_name", ["colorImage", "depthImage", "heatmapImage", "topologyMap"]
)
def test_compost_scan_rejects_audio_extension_in_visual_fields(field_name):
    payload = _make_scan_payload(**{field_name: "downsampledAudio_2026-01-02--03-04-05.wav"})

    with pytest.raises(ValidationError):
        CompostScan.model_validate(json.dumps(payload))


@pytest.mark.parametrize("missing_field", ["colorImage", "transcription", "deviceID"])
def test_compost_scan_rejects_missing_required_fields(missing_field):
    payload = _make_scan_payload()
    del payload[missing_field]

    with pytest.raises(ValidationError):
        CompostScan.model_validate(json.dumps(payload))


def test_compost_scan_fastapi_form_field_accepts_new_and_legacy_json_strings():
    field = ModelField(field_info=FieldInfo.from_annotation(CompostScan), name="data")

    for extra in ({}, {"userTrigger": True}, {"userTrigger": False}):
        parsed, errors = field.validate(
            json.dumps(_make_scan_payload(**extra)), {}, loc=("body", "data")
        )
        assert errors is None
        assert isinstance(parsed, CompostScan)
        assert "userTrigger" not in parsed.model_dump(mode="json")

    parsed_bad, errors_bad = field.validate("{not-valid-json", {}, loc=("body", "data"))
    assert parsed_bad is None
    assert errors_bad is not None


def test_insert_scan_persists_without_user_trigger():
    fake_client = FakeMongoClient()
    driver = MongoDriver(client=fake_client)

    new_scan = CompostScan.model_validate(json.dumps(_make_scan_payload()))
    legacy_scan = CompostScan.model_validate(
        json.dumps(_make_scan_payload(userTrigger=True))
    )

    assert driver.insert_scan(new_scan) is True
    assert driver.insert_scan(legacy_scan) is True

    entries = fake_client["compost_bin_dev"]["compost_entries"].docs
    assert len(entries) == 2
    for doc in entries:
        assert "userTrigger" not in doc
        assert doc["annotated"] is False
        assert "createdAt" in doc
        assert "lastModified" in doc
        assert doc["deviceID"] == "fixture-device-0001"


def test_compost_scan_handler_accepts_payload_without_user_trigger(
    monkeypatch, tmp_path
):
    route_module = _load_compost_scan_route_module(monkeypatch)
    monkeypatch.setattr(route_module, "OUTPUT_DIRECTORY", str(tmp_path))

    fake_client = FakeMongoClient()
    driver = MongoDriver(client=fake_client)

    payload = _make_scan_payload()
    scan = CompostScan.model_validate(json.dumps(payload))
    file_names = [
        payload["colorImage"],
        payload["depthImage"],
        payload["heatmapImage"],
        payload["topologyMap"],
    ]
    uploads = [
        UploadFile(filename=name, file=io.BytesIO(f"synthetic-{name}".encode("utf-8")))
        for name in file_names
    ]
    background_tasks = BackgroundTasks()

    result = asyncio.run(
        route_module.compost_scan(
            files=uploads,
            data=scan,
            background_tasks=background_tasks,
            authenticated=True,
            db=driver,
        )
    )

    assert result == {"status": True, "databaseInsert": True}
    for name in file_names:
        written = tmp_path / payload["deviceID"] / name
        assert written.read_bytes() == f"synthetic-{name}".encode("utf-8")

    seg_queue = fake_client["compost_bin_dev"]["seg_queue"].docs
    assert seg_queue == [
        {"device_id": payload["deviceID"], "img_name": payload["colorImage"]}
    ]

    entries = fake_client["compost_bin_dev"]["compost_entries"].docs
    assert len(entries) == 1
    assert "userTrigger" not in entries[0]
    assert "voiceRecording" not in entries[0]
    assert len(background_tasks.tasks) == 1
    assert background_tasks.tasks[0].func is route_module.segment_image


def test_compost_scan_handler_discards_legacy_wav_without_writing_to_disk(
    monkeypatch, tmp_path
):
    route_module = _load_compost_scan_route_module(monkeypatch)
    monkeypatch.setattr(route_module, "OUTPUT_DIRECTORY", str(tmp_path))

    fake_client = FakeMongoClient()
    driver = MongoDriver(client=fake_client)

    legacy_wav_name = "downsampledAudio_2026-01-02--03-04-05.wav"
    payload = _make_scan_payload(voiceRecording=legacy_wav_name)
    scan = CompostScan.model_validate(json.dumps(payload))
    visual_names = [
        payload["colorImage"],
        payload["depthImage"],
        payload["heatmapImage"],
        payload["topologyMap"],
    ]
    uploads = [
        UploadFile(filename=name, file=io.BytesIO(f"synthetic-{name}".encode("utf-8")))
        for name in [*visual_names, legacy_wav_name]
    ]
    background_tasks = BackgroundTasks()

    result = asyncio.run(
        route_module.compost_scan(
            files=uploads,
            data=scan,
            background_tasks=background_tasks,
            authenticated=True,
            db=driver,
        )
    )

    assert result == {"status": True, "databaseInsert": True}
    device_dir = tmp_path / payload["deviceID"]
    assert sorted(p.name for p in device_dir.iterdir()) == sorted(visual_names)
    assert not (device_dir / legacy_wav_name).exists()

    entries = fake_client["compost_bin_dev"]["compost_entries"].docs
    assert len(entries) == 1
    assert "voiceRecording" not in entries[0]


def test_compost_scan_handler_rejects_unexpected_non_audio_files_and_traversal(
    monkeypatch, tmp_path
):
    from fastapi import HTTPException

    route_module = _load_compost_scan_route_module(monkeypatch)
    monkeypatch.setattr(route_module, "OUTPUT_DIRECTORY", str(tmp_path))

    fake_client = FakeMongoClient()
    driver = MongoDriver(client=fake_client)

    payload = _make_scan_payload()
    scan = CompostScan.model_validate(json.dumps(payload))
    uploads = [
        UploadFile(filename="../escape.jpg", file=io.BytesIO(b"bad")),
    ]

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(
            route_module.compost_scan(
                files=uploads,
                data=scan,
                background_tasks=BackgroundTasks(),
                authenticated=True,
                db=driver,
            )
        )
    assert exc_info.value.status_code == 400
    assert not (tmp_path / "escape.jpg").exists()


@pytest.mark.skipif(
    not (_HAS_AIOFILES and _HAS_MULTIPART),
    reason="aiofiles and python-multipart are required for full HTTP multipart TestClient test",
)
@pytest.mark.parametrize(
    "extra_fields,include_legacy_wav",
    [
        ({}, False),
        ({"userTrigger": True}, False),
        ({"voiceRecording": "downsampledAudio_2026-01-02--03-04-05.wav"}, True),
        (
            {
                "userTrigger": False,
                "voiceRecording": "downsampledAudio_2026-01-02--03-04-05.wav",
            },
            True,
        ),
    ],
)
def test_scan_http_endpoint_accepts_new_and_legacy_multipart_payloads(
    monkeypatch, tmp_path, extra_fields, include_legacy_wav
):
    route_module = _load_compost_scan_route_module(monkeypatch)
    monkeypatch.setattr(route_module, "OUTPUT_DIRECTORY", str(tmp_path))
    monkeypatch.setattr(route_module, "segment_image", lambda *args, **kwargs: True)

    fake_client = FakeMongoClient()
    driver = MongoDriver(client=fake_client)

    monkeypatch.setattr(config, "DEVICE_API_KEYS", Secret("fixture-device-key"))
    security.set_auth_db(driver)
    security.invalidate_key_cache()

    app = FastAPI()
    app.include_router(route_module.router, prefix="/api")
    app.dependency_overrides[route_module.get_scan_db] = lambda: driver

    payload = _make_scan_payload(**extra_fields)
    file_names = [
        payload["colorImage"],
        payload["depthImage"],
        payload["heatmapImage"],
        payload["topologyMap"],
    ]
    multipart_files = [
        ("files", (name, f"synthetic-{name}".encode("utf-8"), "application/octet-stream"))
        for name in file_names
    ]
    if include_legacy_wav:
        multipart_files.append(
            (
                "files",
                (
                    "downsampledAudio_2026-01-02--03-04-05.wav",
                    b"RIFFsynthetic-wav",
                    "audio/wav",
                ),
            )
        )

    try:
        client = TestClient(app)
        resp = client.post(
            "/api/scan",
            headers={"token": "fixture-device-key"},
            files=multipart_files,
            data={"data": json.dumps(payload)},
        )
    finally:
        security.set_auth_db(None)

    assert resp.status_code == 200
    assert resp.json() == {"status": True, "databaseInsert": True}
    device_dir = tmp_path / payload["deviceID"]
    assert sorted(p.name for p in device_dir.iterdir()) == sorted(file_names)
    assert not any(p.suffix == ".wav" for p in device_dir.iterdir())
    entries = fake_client["compost_bin_dev"]["compost_entries"].docs
    assert len(entries) == 1
    assert "userTrigger" not in entries[0]
    assert "voiceRecording" not in entries[0]
