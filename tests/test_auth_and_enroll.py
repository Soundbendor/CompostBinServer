from datetime import timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from pymongo.errors import DuplicateKeyError
import pytest
from starlette.datastructures import Secret

from src.api.routes import enroll, secure_heartbeat
from src.core import config, security
from src.core.database.db_driver import API_KEYS_COLLECTION, MongoDriver, hash_api_key
from src.services.balena_auth import BalenaVerificationResult


class FakeCollection:
    def __init__(self):
        self.docs = []
        self.indexes = []

    def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))
        return "ok"

    def _matches(self, doc, query):
        return all(doc.get(k) == v for k, v in query.items())

    def insert_one(self, doc):
        for existing in self.docs:
            if existing.get("key_hash") == doc.get("key_hash"):
                raise DuplicateKeyError("duplicate key_hash")
            if (
                not doc.get("revoked", False)
                and not existing.get("revoked", False)
                and existing.get("balena_uuid") == doc.get("balena_uuid")
            ):
                raise DuplicateKeyError("duplicate active balena_uuid")
        self.docs.append(dict(doc))
        return SimpleNamespace(acknowledged=True)

    def find_one(self, query, projection=None):
        for doc in self.docs:
            if self._matches(doc, query):
                return dict(doc)
        return None

    def update_one(self, query, update):
        for doc in self.docs:
            if self._matches(doc, query):
                doc.update(update.get("$set", {}))
                return SimpleNamespace(acknowledged=True, matched_count=1, modified_count=1)
        return SimpleNamespace(acknowledged=True, matched_count=0, modified_count=0)

    def update_many(self, query, update):
        modified = 0
        for doc in self.docs:
            if self._matches(doc, query):
                doc.update(update.get("$set", {}))
                modified += 1
        return SimpleNamespace(
            acknowledged=True, matched_count=modified, modified_count=modified
        )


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


@pytest.fixture
def auth_harness(monkeypatch):
    fake_client = FakeMongoClient()
    driver = MongoDriver(client=fake_client)
    driver.ensure_api_key_indexes()

    monkeypatch.setattr(
        config,
        "DEVICE_API_KEYS",
        Secret("fixture-legacy-bin-key,fixture-streamlit-key"),
    )
    security.set_auth_db(driver)
    security.invalidate_key_cache()

    app = FastAPI()
    app.include_router(enroll.router, prefix="/api/auth")
    app.include_router(secure_heartbeat.router, prefix="/api/health")

    verifier_result = {
        "result": BalenaVerificationResult(
            status="verified", device_name="fixture-bin-01"
        )
    }

    def fake_verifier(balena_uuid: str, balena_api_key: str) -> BalenaVerificationResult:
        verifier_result["last_call"] = (balena_uuid, balena_api_key)
        return verifier_result["result"]

    app.dependency_overrides[enroll.get_enroll_db] = lambda: driver
    app.dependency_overrides[enroll.get_balena_verifier] = lambda: fake_verifier

    yield SimpleNamespace(
        client=TestClient(app),
        driver=driver,
        collection=fake_client["compost_bin_dev"][API_KEYS_COLLECTION],
        verifier_result=verifier_result,
    )

    security.set_auth_db(None)


def test_enroll_issues_hashed_key_and_authenticates_subsequent_requests(auth_harness):
    balena_uuid = "0123456789abcdef0123456789abcdef"
    resp = auth_harness.client.post(
        "/api/auth/enroll",
        headers={"Authorization": "Bearer fixture-balena-device-token"},
        json={"balena_uuid": balena_uuid.upper(), "deviceID": "fixture-pi-001"},
    )

    assert resp.status_code == 201
    body = resp.json()
    issued_key = body["apiKey"]
    assert issued_key.startswith("cbs_")
    assert body["balena_uuid"] == balena_uuid
    assert body["deviceID"] == "fixture-pi-001"
    assert body["key_prefix"] == issued_key[:10]

    # Verify only the SHA-256 hash is persisted (never the plaintext key)
    assert len(auth_harness.collection.docs) == 1
    stored = auth_harness.collection.docs[0]
    assert stored["key_hash"] == hash_api_key(issued_key)
    assert issued_key not in str(stored)
    assert stored["device_name"] == "fixture-bin-01"
    assert stored["revoked"] is False
    assert stored["created_at"].tzinfo == timezone.utc

    # Issued key immediately authenticates against protected endpoints
    hb = auth_harness.client.get(
        "/api/health/secure_heartbeat",
        headers={"token": issued_key},
    )
    assert hb.status_code == 200
    assert hb.json() == {"is_alive": True}
    assert auth_harness.collection.docs[0]["last_used_at"] is not None


def test_duplicate_enrollment_returns_409_until_revoked(auth_harness):
    balena_uuid = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    first = auth_harness.client.post(
        "/api/auth/enroll",
        headers={"Authorization": "Bearer fixture-balena-device-token"},
        json={"balena_uuid": balena_uuid, "deviceID": "fixture-pi-002"},
    )
    assert first.status_code == 201
    first_key = first.json()["apiKey"]

    second = auth_harness.client.post(
        "/api/auth/enroll",
        headers={"Authorization": "Bearer fixture-balena-device-token"},
        json={"balena_uuid": balena_uuid, "deviceID": "fixture-pi-002"},
    )
    assert second.status_code == 409

    # Revoke active key and invalidate auth cache
    modified = auth_harness.driver.revoke_api_keys_for_balena_uuid(balena_uuid)
    assert modified == 1
    security.invalidate_key_cache()

    revoked_hb = auth_harness.client.get(
        "/api/health/secure_heartbeat",
        headers={"token": first_key},
    )
    assert revoked_hb.status_code == 401

    # Re-enrollment succeeds after revocation
    third = auth_harness.client.post(
        "/api/auth/enroll",
        headers={"Authorization": "Bearer fixture-balena-device-token"},
        json={"balena_uuid": balena_uuid, "deviceID": "fixture-pi-002"},
    )
    assert third.status_code == 201
    assert third.json()["apiKey"] != first_key


def test_legacy_static_keys_and_missing_invalid_tokens(auth_harness):
    # Static .env fallback keys keep working
    for static_key in ("fixture-legacy-bin-key", "fixture-streamlit-key"):
        resp = auth_harness.client.get(
            "/api/health/secure_heartbeat", headers={"token": static_key}
        )
        assert resp.status_code == 200

    # Missing token returns 400
    missing = auth_harness.client.get("/api/health/secure_heartbeat")
    assert missing.status_code == 400

    # Unknown token returns 401
    bad = auth_harness.client.get(
        "/api/health/secure_heartbeat", headers={"token": "cbs_not_a_real_key"}
    )
    assert bad.status_code == 401


def test_enroll_rejects_missing_or_unauthorized_balena_token(auth_harness):
    missing = auth_harness.client.post(
        "/api/auth/enroll",
        json={
            "balena_uuid": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            "deviceID": "fixture-pi-003",
        },
    )
    assert missing.status_code == 401

    auth_harness.verifier_result["result"] = BalenaVerificationResult(
        status="unauthorized", detail="Bad token"
    )
    rejected = auth_harness.client.post(
        "/api/auth/enroll",
        headers={"Authorization": "Bearer fixture-wrong-token"},
        json={
            "balena_uuid": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
            "deviceID": "fixture-pi-003",
        },
    )
    assert rejected.status_code == 401


def test_enroll_returns_503_when_openbalena_unreachable(auth_harness):
    auth_harness.verifier_result["result"] = BalenaVerificationResult(
        status="upstream_error", detail="Upstream timeout"
    )
    resp = auth_harness.client.post(
        "/api/auth/enroll",
        headers={"Authorization": "Bearer fixture-balena-device-token"},
        json={
            "balena_uuid": "cccccccccccccccccccccccccccccccc",
            "deviceID": "fixture-pi-004",
        },
    )
    assert resp.status_code == 503


def test_enroll_validates_uuid_and_device_id_against_injection(auth_harness):
    bad_uuid = auth_harness.client.post(
        "/api/auth/enroll",
        headers={"Authorization": "Bearer fixture-balena-device-token"},
        json={
            "balena_uuid": "abc' or true or uuid eq '",
            "deviceID": "fixture-pi-005",
        },
    )
    assert bad_uuid.status_code == 422

    bad_device_id = auth_harness.client.post(
        "/api/auth/enroll",
        headers={"Authorization": "Bearer fixture-balena-device-token"},
        json={
            "balena_uuid": "dddddddddddddddddddddddddddddddd",
            "deviceID": "../../etc/passwd",
        },
    )
    assert bad_device_id.status_code == 422


def test_verified_key_cache_expires():
    now = [100.0]
    cache = security._VerifiedKeyCache(clock=lambda: now[0])
    cache.add("hash-1", ttl_seconds=10.0)
    assert cache.contains_valid("hash-1") is True

    now[0] = 109.9
    assert cache.contains_valid("hash-1") is True

    now[0] = 110.0
    assert cache.contains_valid("hash-1") is False
