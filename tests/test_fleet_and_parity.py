import ast
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from fastapi_pagination import add_pagination
import httpx
from pymongo.errors import OperationFailure
import pytest
from starlette.datastructures import Secret

from src.api.routes import fleet_summary, get_device_list, get_image_info, media
from src.core import config, security
from src.core.database.db_driver import API_KEYS_COLLECTION, MongoDriver
from src.models.annotation import Annotation
from src.models.compost_scan import CompostScan
from src.services.balena_fleet import (
    BalenaDeviceRecord,
    BalenaFleetDirectory,
    BalenaFleetSnapshot,
)


def _mock_httpx_client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


class FakeScanCollection:
    """In-memory collection supporting distinct, update_one, find, count_documents, aggregate."""

    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]
        self.last_projection = None
        self.last_query = None
        self.last_sort = None
        self.last_pipeline = None
        self.fail_distinct = False
        self.fail_aggregate = False

    def distinct(self, field, filter=None):
        if self.fail_distinct:
            raise OperationFailure("simulated failure")
        seen = []
        for doc in self.docs:
            if filter and "colorImage" in filter and "$exists" in filter["colorImage"]:
                if ("colorImage" in doc) != filter["colorImage"]["$exists"]:
                    continue
            val = doc.get(field)
            if val is not None and val not in seen:
                seen.append(val)
        return seen

    def update_one(self, query, update):
        for doc in self.docs:
            if all(doc.get(k) == v for k, v in query.items()):
                doc.update(update.get("$set", {}))
                return SimpleNamespace(acknowledged=True, matched_count=1, modified_count=1)
        return SimpleNamespace(acknowledged=True, matched_count=0, modified_count=0)

    def _filter_docs(self, query):
        result = []
        for doc in self.docs:
            matched = True
            for key, cond in (query or {}).items():
                if isinstance(cond, dict):
                    if "$gt" in cond:
                        val = doc.get(key)
                        if val is None or not (val > cond["$gt"]):
                            matched = False
                            break
                    elif "$exists" in cond:
                        if (key in doc) != cond["$exists"]:
                            matched = False
                            break
                else:
                    if doc.get(key) != cond:
                        matched = False
                        break
            if matched:
                result.append(doc)
        return result

    def count_documents(self, query):
        return len(self._filter_docs(query))

    def find(self, query=None, projection=None, skip=0, limit=None, sort=None):
        self.last_query = query
        self.last_projection = projection
        self.last_sort = sort
        matched = [dict(d) for d in self._filter_docs(query)]
        if isinstance(sort, dict):
            for field, direction in reversed(list(sort.items())):
                matched.sort(
                    key=lambda d: d.get(field) or datetime.min,
                    reverse=(direction < 0),
                )
        if skip:
            matched = matched[skip:]
        if limit is not None:
            matched = matched[:limit]
        if projection:
            include_fields = {k for k, v in projection.items() if v == 1}
            exclude_fields = {k for k, v in projection.items() if v == 0}
            projected = []
            for doc in matched:
                if include_fields:
                    row = {k: v for k, v in doc.items() if k in include_fields}
                else:
                    row = {k: v for k, v in doc.items() if k not in exclude_fields}
                if "_id" in exclude_fields:
                    row.pop("_id", None)
                projected.append(row)
            return projected
        return matched

    def aggregate(self, pipeline):
        self.last_pipeline = pipeline
        if self.fail_aggregate:
            raise OperationFailure("simulated aggregate failure")

        # Emulate the exact pipeline semantics used by get_fleet_scan_summaries
        docs = [d for d in self.docs if "colorImage" in d]
        docs.sort(
            key=lambda d: (
                d["createdAt"].replace(tzinfo=timezone.utc)
                if isinstance(d.get("createdAt"), datetime) and d["createdAt"].tzinfo is None
                else (
                    d["createdAt"].astimezone(timezone.utc)
                    if isinstance(d.get("createdAt"), datetime)
                    else datetime.min.replace(tzinfo=timezone.utc)
                )
            ),
            reverse=True,
        )

        grouped = {}
        for doc in docs:
            device_id = doc.get("deviceID")
            if device_id not in grouped:
                grouped[device_id] = {
                    "deviceID": device_id,
                    "scan_count": 0,
                    "latest_scan_at": None,
                    "first_scan_at": None,
                    "latest_color_image": doc.get("colorImage"),
                    "latest_total_weight": doc.get("total_weight"),
                    "latest_balena_uuid": None,
                }
            entry = grouped[device_id]
            entry["scan_count"] += 1
            dt = doc.get("createdAt")
            if dt is not None:
                if entry["latest_scan_at"] is None or dt > entry["latest_scan_at"]:
                    entry["latest_scan_at"] = dt
                if entry["first_scan_at"] is None or dt < entry["first_scan_at"]:
                    entry["first_scan_at"] = dt
            if entry["latest_balena_uuid"] is None:
                raw_uuid = doc.get("balena_uuid")
                if raw_uuid is not None and str(raw_uuid).strip():
                    entry["latest_balena_uuid"] = raw_uuid

        return list(grouped.values())


class FakeDatabase:
    def __init__(self, scans=None, api_keys=None):
        self.collections = {
            "compost_entries": FakeScanCollection(scans),
            API_KEYS_COLLECTION: FakeScanCollection(api_keys),
        }

    def __getitem__(self, name):
        if name not in self.collections:
            self.collections[name] = FakeScanCollection()
        return self.collections[name]


class FakeMongoClient:
    def __init__(self, scans=None, api_keys=None):
        self.databases = {
            "compost_bin_dev": FakeDatabase(scans=scans, api_keys=api_keys),
            "compost_bin_logs": FakeDatabase(),
        }

    def __getitem__(self, name):
        if name not in self.databases:
            self.databases[name] = FakeDatabase()
        return self.databases[name]


class StaticFleetDirectory:
    def __init__(self, snapshot: BalenaFleetSnapshot):
        self._snapshot = snapshot

    def get_snapshot(self) -> BalenaFleetSnapshot:
        return self._snapshot


# ---------------------------------------------------------------------------
# 1. CompostScan model additive balena_uuid
# ---------------------------------------------------------------------------


def test_compost_scan_accepts_optional_balena_uuid_and_preserves_legacy_payload():
    base_payload = {
        "colorImage": "colorImage_2026-01-02--03-04-05.jpg",
        "depthImage": "depthImage_2026-01-02--03-04-05.jpg",
        "heatmapImage": "heatmapImage_2026-01-02--03-04-05.jpg",
        "topologyMap": "topologyMap_2026-01-02--03-04-05.ply",
        "voiceRecording": "voiceRecording_2026-01-02--03-04-05.wav",
        "total_weight": 1250.5,
        "weight_delta": 120.0,
        "temperature": 21.5,
        "pressure": 1013.2,
        "humidity": 52.0,
        "iaq": 65.0,
        "co2_eq": 510.0,
        "tvoc": 0.4,
        "transcription": "banana peel",
        "userTrigger": True,
        "deviceID": "fixture-pi-001",
        "commitID": "abc1234",
    }

    legacy_scan = CompostScan(**base_payload)
    assert legacy_scan.balena_uuid is None
    assert "voiceRecording" not in legacy_scan.model_dump(mode="json")

    new_payload = dict(base_payload, balena_uuid="0123456789abcdef0123456789abcdef")
    new_payload.pop("voiceRecording", None)
    new_payload.pop("userTrigger", None)
    new_scan = CompostScan(**new_payload)
    assert new_scan.balena_uuid == "0123456789abcdef0123456789abcdef"
    assert "voiceRecording" not in new_scan.model_dump(mode="json")


# ---------------------------------------------------------------------------
# 2. MongoDriver unit tests
# ---------------------------------------------------------------------------


def test_update_annotation_sets_annotated_boolean():
    client = FakeMongoClient(
        scans=[
            {
                "deviceID": "fixture-pi-001",
                "colorImage": "colorImage_2026-01-02--03-04-05.jpg",
                "annotated": False,
            }
        ]
    )
    driver = MongoDriver(client=client)

    ok = driver.update_annotation(
        "fixture-pi-001",
        "colorImage_2026-01-02--03-04-05.jpg",
        [Annotation(object_name="apple", waste_type="compost", xy_coord_list=[[1.0, 2.0]])],
    )
    assert ok is True
    doc = client["compost_bin_dev"]["compost_entries"].docs[0]
    assert doc["annotated"] is True
    assert len(doc["app_annotation"]) == 1

    ok_clear = driver.update_annotation(
        "fixture-pi-001",
        "colorImage_2026-01-02--03-04-05.jpg",
        [],
    )
    assert ok_clear is True
    assert doc["annotated"] is False
    assert doc["app_annotation"] == []


def test_db_driver_fleet_summaries_and_enrolled_devices():
    t1 = datetime(2026, 2, 1, 10, 0, 0)
    t2 = datetime(2026, 2, 2, 10, 0, 0)
    client = FakeMongoClient(
        scans=[
            {
                "deviceID": "fixture-pi-001",
                "colorImage": "colorImage_2026-02-01--10-00-00.jpg",
                "total_weight": 100.0,
                "createdAt": t1,
                "balena_uuid": "AABBCCDDEEFF00112233445566778899",
            },
            {
                "deviceID": "fixture-pi-001",
                "colorImage": "colorImage_2026-02-02--10-00-00.jpg",
                "total_weight": 250.5,
                "createdAt": t2,
                "balena_uuid": None,
            },
            {
                # Record lacking colorImage must be ignored
                "deviceID": "fixture-no-color",
                "total_weight": 50.0,
                "createdAt": t2,
            },
        ],
        api_keys=[
            {
                "deviceID": "fixture-pi-001",
                "balena_uuid": "AABBCCDDEEFF00112233445566778899",
                "device_name": "kitchen-bin",
                "revoked": False,
                "last_used_at": datetime(2026, 2, 3, 12, 0, 0, tzinfo=timezone.utc),
            },
            {
                "deviceID": "fixture-revoked",
                "balena_uuid": "11111111111111111111111111111111",
                "device_name": "revoked-bin",
                "revoked": True,
                "last_used_at": None,
            },
        ],
    )
    driver = MongoDriver(client=client)

    summaries = driver.get_fleet_scan_summaries()
    assert len(summaries) == 1
    assert summaries[0] == {
        "deviceID": "fixture-pi-001",
        "scan_count": 2,
        "latest_scan_at": t2,
        "first_scan_at": t1,
        "latest_color_image": "colorImage_2026-02-02--10-00-00.jpg",
        "latest_total_weight": 250.5,
        "latest_balena_uuid": "aabbccddeeff00112233445566778899",
    }

    pipeline = client["compost_bin_dev"]["compost_entries"].last_pipeline
    assert pipeline[0] == {"$match": {"colorImage": {"$exists": True}}}
    assert pipeline[1] == {"$sort": {"createdAt": -1}}
    assert pipeline[2]["$group"]["_id"] == "$deviceID"

    enrolled = driver.get_enrolled_devices_by_id()
    assert list(enrolled.keys()) == ["fixture-pi-001"]
    assert enrolled["fixture-pi-001"]["balena_uuid"] == "aabbccddeeff00112233445566778899"
    assert enrolled["fixture-pi-001"]["device_name"] == "kitchen-bin"


# ---------------------------------------------------------------------------
# 3. BalenaFleetDirectory (PineJS encoding, tag indexing, TTL, fail-open)
# ---------------------------------------------------------------------------


def test_balena_fleet_directory_pinejs_query_tags_and_ttl_cache():
    seen_requests = []
    now = [100.0]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            {
                "raw_path": request.url.raw_path,
                "auth": request.headers.get("Authorization"),
            }
        )
        return httpx.Response(
            200,
            json={
                "d": [
                    {
                        "uuid": "0123456789ABCDEF0123456789ABCDEF",
                        "device_name": "lab-bin-01",
                        "is_online": True,
                        "last_connectivity_event": "2026-03-01T12:00:00.000Z",
                        "device_tag": [
                            {"tag_key": "RPI_SERIAL", "value": "fixture-serial-01"},
                            {"tag_key": "BME688_CALIBRATED_STATE", "value": "calibrated"},
                            {"tag_key": "OTHER_TAG", "value": "ignored"},
                        ],
                    }
                ]
            },
        )

    with _mock_httpx_client(handler) as client:
        directory = BalenaFleetDirectory(
            api_url="api.example.invalid",
            api_key="fixture-read-key",
            ttl_seconds=60.0,
            clock=lambda: now[0],
            client=client,
        )
        snap1 = directory.get_snapshot()
        assert len(seen_requests) == 1
        raw_path = seen_requests[0]["raw_path"]
        assert (
            raw_path
            == b"/v6/device?$select=uuid,device_name,is_online,last_connectivity_event&$expand=device_tag($select=tag_key,value)"
        )
        assert b"%24select" not in raw_path
        assert b"%24expand" not in raw_path
        assert seen_requests[0]["auth"] == "Bearer fixture-read-key"

        rec_by_uuid = snap1.by_uuid["0123456789abcdef0123456789abcdef"]
        rec_by_serial = snap1.by_serial["fixture-serial-01"]
        assert rec_by_uuid == rec_by_serial
        assert rec_by_uuid.device_name == "lab-bin-01"
        assert rec_by_uuid.is_online is True
        assert rec_by_uuid.bme688_state == "calibrated"

        # Within TTL: cached, no second upstream request
        now[0] = 159.0
        snap2 = directory.get_snapshot()
        assert snap2 is snap1
        assert len(seen_requests) == 1

        # Past TTL: triggers refresh
        now[0] = 160.0
        directory.get_snapshot()
        assert len(seen_requests) == 2


def test_balena_fleet_directory_fail_open_on_empty_key_and_upstream_errors():
    now = [10.0]
    mode = ["ok"]

    def handler(request: httpx.Request) -> httpx.Response:
        if mode[0] == "ok":
            return httpx.Response(
                200,
                json={
                    "d": [
                        {
                            "uuid": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                            "device_name": "cached-bin",
                            "is_online": True,
                            "device_tag": [
                                {"tag_key": "RPI_SERIAL", "value": "fixture-cached-01"}
                            ],
                        }
                    ]
                },
            )
        if mode[0] == "http_502":
            return httpx.Response(502)
        raise httpx.ConnectError("upstream down", request=request)

    # Empty key fails open without hitting HTTP
    called = []
    with _mock_httpx_client(lambda req: called.append(req) or httpx.Response(200)) as client:
        empty_dir = BalenaFleetDirectory(
            api_url="https://api.example.invalid",
            api_key="   ",
            client=client,
        )
        empty_snap = empty_dir.get_snapshot()
        assert empty_snap.by_uuid == {}
        assert empty_snap.by_serial == {}
        assert called == []

    # Populated cache survives HTTP 502 and transport errors after TTL expiry
    with _mock_httpx_client(handler) as client:
        directory = BalenaFleetDirectory(
            api_url="https://api.example.invalid",
            api_key="fixture-read-key",
            ttl_seconds=30.0,
            clock=lambda: now[0],
            client=client,
        )
        initial = directory.get_snapshot()
        assert "fixture-cached-01" in initial.by_serial

        now[0] = 100.0
        mode[0] = "http_502"
        after_502 = directory.get_snapshot()
        assert after_502.by_serial["fixture-cached-01"].device_name == "cached-bin"

        now[0] = 200.0
        mode[0] = "transport"
        after_err = directory.get_snapshot()
        assert after_err.by_serial["fixture-cached-01"].device_name == "cached-bin"


# ---------------------------------------------------------------------------
# 4. GET /api/fleet_summary (3-tier precedence + sorting + auth)
# ---------------------------------------------------------------------------


def test_fleet_summary_three_tier_precedence_and_sorting(monkeypatch):
    monkeypatch.setattr(config, "DEVICE_API_KEYS", Secret("fixture-streamlit-key"))
    security.set_auth_db(None)
    security.invalidate_key_cache()

    t_old = datetime(2026, 1, 10, 8, 0, 0)
    t_mid = datetime(2026, 2, 10, 8, 0, 0, tzinfo=timezone.utc)
    t_new = datetime(2026, 3, 10, 8, 0, 0)

    fake_client = FakeMongoClient(
        scans=[
            # Matched via enrolled balena_uuid -> Tier 1 (live name overrides enrolled name)
            {
                "deviceID": "fixture-dev-uuid",
                "colorImage": "colorImage_2026-03-10--08-00-00.jpg",
                "total_weight": 500.0,
                "createdAt": t_new,
            },
            # Matched via scan latest_balena_uuid -> Tier 1
            {
                "deviceID": "fixture-dev-scan-uuid",
                "colorImage": "colorImage_2026-02-10--08-00-00.jpg",
                "total_weight": 400.0,
                "createdAt": t_mid,
                "balena_uuid": "22222222222222222222222222222222",
            },
            # Matched via RPI_SERIAL tag -> Tier 1
            {
                "deviceID": "fixture-dev-serial",
                "colorImage": "colorImage_2026-02-10--08-00-00.jpg",
                "total_weight": 300.0,
                "createdAt": t_mid,
            },
            # No live match, but has api_keys.device_name -> Tier 2
            {
                "deviceID": "fixture-dev-enrolled",
                "colorImage": "colorImage_2026-01-10--08-00-00.jpg",
                "total_weight": 200.0,
                "createdAt": t_old,
            },
            # Neither live nor enrolled -> Tier 3
            {
                "deviceID": "fixture-dev-legacy",
                "colorImage": "colorImage_2026-01-10--08-00-00.jpg",
                "total_weight": 100.0,
                "createdAt": t_old,
            },
        ],
        api_keys=[
            {
                "deviceID": "fixture-dev-uuid",
                "balena_uuid": "11111111111111111111111111111111",
                "device_name": "stale-enrolled-name",
                "revoked": False,
            },
            {
                "deviceID": "fixture-dev-enrolled",
                "balena_uuid": "44444444444444444444444444444444",
                "device_name": "enrolled-only-bin",
                "revoked": False,
            },
            # Enrolled with 0 scans (should sort at bottom, nulls last)
            {
                "deviceID": "fixture-dev-no-scans",
                "balena_uuid": "55555555555555555555555555555555",
                "device_name": "zero-scan-bin",
                "revoked": False,
            },
        ],
    )
    driver = MongoDriver(client=fake_client)

    rec1 = BalenaDeviceRecord(
        uuid="11111111111111111111111111111111",
        device_name="live-renamed-bin",
        is_online=True,
        bme688_state="calibrated",
    )
    rec2 = BalenaDeviceRecord(
        uuid="22222222222222222222222222222222",
        device_name="scan-uuid-bin",
        is_online=False,
        bme688_state="warming_up",
    )
    rec3 = BalenaDeviceRecord(
        uuid="33333333333333333333333333333333",
        device_name="serial-tag-bin",
        is_online=True,
        rpi_serial="fixture-dev-serial",
        bme688_state="calibrated",
    )
    snapshot = BalenaFleetSnapshot(
        by_uuid={rec1.uuid: rec1, rec2.uuid: rec2, rec3.uuid: rec3},
        by_serial={"fixture-dev-serial": rec3},
    )

    app = FastAPI()
    app.include_router(fleet_summary.router, prefix="/api")
    app.dependency_overrides[fleet_summary.get_fleet_db] = lambda: driver
    app.dependency_overrides[fleet_summary.get_fleet_directory] = (
        lambda: StaticFleetDirectory(snapshot)
    )
    client = TestClient(app)

    # Auth required
    assert client.get("/api/fleet_summary").status_code == 400
    assert (
        client.get("/api/fleet_summary", headers={"token": "wrong"}).status_code == 401
    )

    resp = client.get(
        "/api/fleet_summary", headers={"token": "fixture-streamlit-key"}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] is True

    devices = body["devices"]
    # Verify sort order: latest_scan_at desc, tie-break deviceID asc, nulls last
    assert [d["deviceID"] for d in devices] == [
        "fixture-dev-uuid",
        "fixture-dev-scan-uuid",
        "fixture-dev-serial",
        "fixture-dev-enrolled",
        "fixture-dev-legacy",
        "fixture-dev-no-scans",
    ]

    by_id = {d["deviceID"]: d for d in devices}

    # Tier 1 via api_keys.balena_uuid
    assert by_id["fixture-dev-uuid"]["name_source"] == "openbalena_live"
    assert by_id["fixture-dev-uuid"]["display_name"] == "live-renamed-bin"
    assert by_id["fixture-dev-uuid"]["is_online"] is True
    assert by_id["fixture-dev-uuid"]["bme688_state"] == "calibrated"
    assert by_id["fixture-dev-uuid"]["balena_uuid"] == "11111111111111111111111111111111"

    # Tier 1 via scan latest_balena_uuid
    assert by_id["fixture-dev-scan-uuid"]["name_source"] == "openbalena_live"
    assert by_id["fixture-dev-scan-uuid"]["display_name"] == "scan-uuid-bin"
    assert by_id["fixture-dev-scan-uuid"]["is_online"] is False
    assert by_id["fixture-dev-scan-uuid"]["bme688_state"] == "warming_up"

    # Tier 1 via RPI_SERIAL tag
    assert by_id["fixture-dev-serial"]["name_source"] == "openbalena_live"
    assert by_id["fixture-dev-serial"]["display_name"] == "serial-tag-bin"
    assert by_id["fixture-dev-serial"]["balena_uuid"] == "33333333333333333333333333333333"

    # Tier 2 via api_keys.device_name
    assert by_id["fixture-dev-enrolled"]["name_source"] == "openbalena_enrolled"
    assert by_id["fixture-dev-enrolled"]["display_name"] == "enrolled-only-bin"
    assert by_id["fixture-dev-enrolled"]["balena_uuid"] == "44444444444444444444444444444444"
    assert by_id["fixture-dev-enrolled"]["is_online"] is None
    assert by_id["fixture-dev-enrolled"]["bme688_state"] is None

    # Tier 3 fallback
    assert by_id["fixture-dev-legacy"]["name_source"] == "device_id"
    assert by_id["fixture-dev-legacy"]["display_name"] is None
    assert by_id["fixture-dev-legacy"]["balena_uuid"] is None

    # Zero-scan enrolled device
    assert by_id["fixture-dev-no-scans"]["scan_count"] == 0
    assert by_id["fixture-dev-no-scans"]["latest_scan_at"] is None
    assert by_id["fixture-dev-no-scans"]["name_source"] == "openbalena_enrolled"


# ---------------------------------------------------------------------------
# 5. GET /api/get_device_list (empty DB returns 200, DB error returns 500)
# ---------------------------------------------------------------------------


def test_get_device_list_empty_and_error_handling(monkeypatch):
    monkeypatch.setattr(config, "DEVICE_API_KEYS", Secret("fixture-streamlit-key"))
    security.set_auth_db(None)
    security.invalidate_key_cache()

    fake_client = FakeMongoClient(scans=[])
    driver = MongoDriver(client=fake_client)

    app = FastAPI()
    app.include_router(get_device_list.router, prefix="/api")
    app.dependency_overrides[get_device_list.get_db] = lambda: driver
    client = TestClient(app)
    headers = {"token": "fixture-streamlit-key"}

    # Empty collection returns 200 with empty list, NOT 500
    empty_resp = client.get("/api/get_device_list", headers=headers)
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"status": True, "devices": []}

    # Populated collection returns device IDs
    fake_client["compost_bin_dev"]["compost_entries"].docs.append(
        {"deviceID": "fixture-pi-001", "colorImage": "colorImage_2026-01-01--00-00-00.jpg"}
    )
    ok_resp = client.get("/api/get_device_list", headers=headers)
    assert ok_resp.status_code == 200
    assert ok_resp.json() == {"status": True, "devices": ["fixture-pi-001"]}

    # Driver returning False (DB OperationFailure) returns 500
    fake_client["compost_bin_dev"]["compost_entries"].fail_distinct = True
    err_resp = client.get("/api/get_device_list", headers=headers)
    assert err_resp.status_code == 500


# ---------------------------------------------------------------------------
# 6. GET /api/get_image_info (lazy DI + additive projection parity)
# ---------------------------------------------------------------------------


def test_get_image_info_additive_projection_and_legacy_parity(monkeypatch):
    monkeypatch.setattr(config, "DEVICE_API_KEYS", Secret("fixture-streamlit-key"))
    security.set_auth_db(None)
    security.invalidate_key_cache()

    scan_doc = {
        "_id": "internal-mongo-id",
        "colorImage": "colorImage_2026-03-01--12-00-00.jpg",
        "depthImage": "depthImage_2026-03-01--12-00-00.jpg",
        "heatmapImage": "heatmapImage_2026-03-01--12-00-00.jpg",
        "topologyMap": "topologyMap_2026-03-01--12-00-00.ply",
        "voiceRecording": "voiceRecording_2026-03-01--12-00-00.wav",
        "segmentImage": "segmentImage_2026-03-01--12-00-00.jpg",
        "segmentResults": "labels_2026-03-01--12-00-00.json",
        "weight_delta": 85.5,
        "total_weight": 910.2,
        "temperature": 22.1,
        "pressure": 1012.0,
        "humidity": 48.0,
        "iaq": 50.0,
        "co2_eq": 490.0,
        "tvoc": 0.3,
        "transcription": "coffee grounds",
        "hasCustomTranscription": True,
        "userTrigger": False,
        "createdAt": datetime(2026, 3, 1, 12, 0, 0),
        "lastModified": datetime(2026, 3, 1, 12, 5, 0),
        "commitID": "deadbeef",
        "deviceID": "fixture-pi-001",
        "annotated": True,
        "app_annotation": [
            {"object_name": "coffee", "waste_type": "compost", "xy_coord_list": [[0, 0]]}
        ],
        "balena_uuid": "0123456789abcdef0123456789abcdef",
        "unprojected_internal_field": "should-not-leak",
    }

    fake_client = FakeMongoClient(scans=[scan_doc])
    driver = MongoDriver(client=fake_client)

    app = FastAPI()
    app.include_router(get_image_info.router, prefix="/api")
    add_pagination(app)
    app.dependency_overrides[get_image_info.get_db] = lambda: driver
    client = TestClient(app)

    resp = client.get(
        "/api/get_image_info",
        params={
            "deviceID": "fixture-pi-001",
            "after_date": "2026-01-01",
            "after_time": "00:00:00",
        },
        headers={"token": "fixture-streamlit-key"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    item = body["items"][0]

    # Legacy smart-bin-app keys preserved
    legacy_keys = {
        "colorImage",
        "segmentImage",
        "segmentResults",
        "weight_delta",
        "total_weight",
        "temperature",
        "pressure",
        "humidity",
        "iaq",
        "co2_eq",
        "tvoc",
        "transcription",
        "commitID",
        "deviceID",
        "annotated",
    }
    # Additive parity keys included (voiceRecording intentionally omitted for privacy)
    additive_keys = {
        "depthImage",
        "heatmapImage",
        "topologyMap",
        "userTrigger",
        "createdAt",
        "lastModified",
        "hasCustomTranscription",
        "app_annotation",
        "balena_uuid",
    }
    assert legacy_keys.issubset(item.keys())
    assert additive_keys.issubset(item.keys())
    assert "_id" not in item
    assert "voiceRecording" not in item
    assert "unprojected_internal_field" not in item

    projection = fake_client["compost_bin_dev"]["compost_entries"].last_projection
    assert projection["_id"] == 0
    assert "voiceRecording" not in projection
    for key in legacy_keys | additive_keys:
        assert projection[key] == 1


# ---------------------------------------------------------------------------
# 7. GET /api/media/{deviceID}/{file_name} (content types, caching, traversal)
# ---------------------------------------------------------------------------


@pytest.fixture
def media_route_harness(tmp_path, monkeypatch):
    storage_dir = tmp_path / "data"
    device_dir = storage_dir / "fixture-device-0001"
    device_dir.mkdir(parents=True)

    (device_dir / "colorImage_2026-01-02--03-04-05.jpg").write_bytes(b"\xff\xd8\xffdemo-jpg")
    (device_dir / "heatmapImage_2026-01-02--03-04-05.png").write_bytes(b"\x89PNGdemo-png")
    (device_dir / "topologyMap_2026-01-02--03-04-05.ply").write_bytes(b"ply\nformat ascii 1.0\n")
    (device_dir / "downsampledAudio_2026-01-02--03-04-05.wav").write_bytes(b"RIFFdemo-wav")

    secret_file = tmp_path / "secret.txt"
    secret_file.write_text("TOP_SECRET_VALUE", encoding="utf-8")

    # Symlink inside device_dir escaping storage_dir
    (device_dir / "escape.jpg").symlink_to(secret_file)

    monkeypatch.setattr(media, "STORAGE_DIR", str(storage_dir))
    monkeypatch.setattr(config, "DEVICE_API_KEYS", Secret("fixture-streamlit-key"))
    security.set_auth_db(None)
    security.invalidate_key_cache()

    app = FastAPI()
    app.include_router(media.router, prefix="/api")
    return TestClient(app), {"token": "fixture-streamlit-key"}


def test_media_serves_jpg_png_and_binary_with_cache_header(media_route_harness):
    client, headers = media_route_harness

    # Auth required
    assert client.get("/api/media/fixture-device-0001/colorImage_2026-01-02--03-04-05.jpg").status_code == 400
    assert (
        client.get(
            "/api/media/fixture-device-0001/colorImage_2026-01-02--03-04-05.jpg",
            headers={"token": "invalid"},
        ).status_code
        == 401
    )

    jpg = client.get(
        "/api/media/fixture-device-0001/colorImage_2026-01-02--03-04-05.jpg",
        headers=headers,
    )
    assert jpg.status_code == 200
    assert jpg.headers["content-type"].startswith("image/jpeg")
    assert jpg.headers["cache-control"] == "private, max-age=3600"
    assert jpg.content == b"\xff\xd8\xffdemo-jpg"

    png = client.get(
        "/api/media/fixture-device-0001/heatmapImage_2026-01-02--03-04-05.png",
        headers=headers,
    )
    assert png.status_code == 200
    assert png.headers["content-type"].startswith("image/png")
    assert png.headers["cache-control"] == "private, max-age=3600"
    assert png.content == b"\x89PNGdemo-png"

    ply = client.get(
        "/api/media/fixture-device-0001/topologyMap_2026-01-02--03-04-05.ply",
        headers=headers,
    )
    assert ply.status_code == 200
    assert ply.headers["content-type"].startswith("application/octet-stream")
    assert ply.headers["cache-control"] == "private, max-age=3600"
    assert ply.content == b"ply\nformat ascii 1.0\n"

    missing = client.get(
        "/api/media/fixture-device-0001/missing_file.jpg",
        headers=headers,
    )
    assert missing.status_code == 404


@pytest.mark.parametrize(
    "url_path",
    [
        "/api/media/..device/colorImage_2026-01-02--03-04-05.jpg",
        "/api/media/fixture-device-0001/%2e%2e",
        "/api/media/fixture-device-0001/sub%5csecret.txt",
        "/api/media/fixture-device-0001/evil..jpg",
        "/api/media/fixture-device-0001/escape.jpg",
    ],
)
def test_media_rejects_path_traversal_and_symlink_escape(media_route_harness, url_path):
    client, headers = media_route_harness
    resp = client.get(url_path, headers=headers)
    assert resp.status_code == 400
    assert b"TOP_SECRET_VALUE" not in resp.content


@pytest.mark.parametrize(
    "audio_name",
    [
        "downsampledAudio_2026-01-02--03-04-05.wav",
        "voiceRecording_2026-01-02--03-04-05.WAV",
        "nonexistent_speech.mp3",
    ],
)
def test_media_blocks_audio_downloads_even_when_file_exists(media_route_harness, audio_name):
    client, headers = media_route_harness
    resp = client.get(f"/api/media/fixture-device-0001/{audio_name}", headers=headers)
    assert resp.status_code == 400
    assert b"RIFFdemo-wav" not in resp.content


# ---------------------------------------------------------------------------
# 8. Router registration sanity check (without triggering unrelated MongoDriver)
# ---------------------------------------------------------------------------


def test_api_router_registers_fleet_summary_and_media():
    router_path = Path(__file__).resolve().parents[1] / "src" / "api" / "router.py"
    source = router_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    included = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "include_router"
            and node.args
            and isinstance(node.args[0], ast.Attribute)
            and isinstance(node.args[0].value, ast.Name)
        ):
            included.add(f"{node.args[0].value.id}.{node.args[0].attr}")
    assert "fleet_summary.router" in included
    assert "media.router" in included
