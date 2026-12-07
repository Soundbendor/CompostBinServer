import hashlib
import hmac
import logging
import os
from pathlib import Path
import re
import secrets
import threading
from time import monotonic
from typing import Any, Callable, Dict, Optional

from dotenv import load_dotenv
from fastapi import HTTPException, Request, Security
from fastapi.security.api_key import APIKeyHeader
from starlette.status import HTTP_400_BAD_REQUEST, HTTP_401_UNAUTHORIZED

from src.core import config
from src.core.database.db_driver import MongoDriver, hash_api_key
from src.core.messages import (
    AUTH_REQ,
    NO_API_KEY,
)

logger = logging.getLogger(__name__)

api_device_key = APIKeyHeader(
    name="token", auto_error=False, scheme_name="Device access token"
)


class _VerifiedKeyCache:
    """Short-lived TTL cache for verified MongoDB API key hashes."""

    def __init__(self, clock: Callable[[], float] = monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: Dict[str, float] = {}

    def contains_valid(self, key_hash: str) -> bool:
        now = self._clock()
        with self._lock:
            expires_at = self._entries.get(key_hash)
            if expires_at is None:
                return False
            if now >= expires_at:
                self._entries.pop(key_hash, None)
                return False
            return True

    def add(self, key_hash: str, ttl_seconds: float) -> None:
        if ttl_seconds <= 0:
            return
        expires_at = self._clock() + ttl_seconds
        with self._lock:
            self._entries[key_hash] = expires_at

    def invalidate(self, key_hash: Optional[str] = None) -> None:
        with self._lock:
            if key_hash is None:
                self._entries.clear()
            else:
                self._entries.pop(key_hash, None)


_auth_db_lock = threading.Lock()
_auth_db: Optional[Any] = None
_key_cache = _VerifiedKeyCache()


def set_auth_db(db: Optional[Any]) -> None:
    """Override the MongoDriver used by validate_request (primarily for tests)."""
    global _auth_db
    with _auth_db_lock:
        _auth_db = db
    _key_cache.invalidate()


def get_auth_db() -> Optional[Any]:
    """Lazily initialize the MongoDriver used for API key verification."""
    global _auth_db
    with _auth_db_lock:
        if _auth_db is None:
            try:
                _auth_db = MongoDriver()
            except Exception as exc:
                logger.warning(
                    "Unable to initialize MongoDriver for API key lookup (%s).",
                    type(exc).__name__,
                )
                return None
        return _auth_db


def invalidate_key_cache(key_hash: Optional[str] = None) -> None:
    _key_cache.invalidate(key_hash)


def _matches_static_key(device_key: str) -> bool:
    raw_keys = str(config.DEVICE_API_KEYS)
    for candidate in raw_keys.split(","):
        key = candidate.strip()
        if key and secrets.compare_digest(device_key, key):
            return True
    return False


# Validate requests from the webhook, this should be used only where the webhook should be able to access
async def validate_webhook_request(request: Request) -> bool:

    # Load api key from environment file
    load_dotenv()
    key = os.getenv("WEBHOOK_KEY")
    if not key:
        raise HTTPException(status_code=500, detail="Failed to load webhook API key.")
    # WARN: is request.body valid?
    msg_b = await request.body()
    digest = hmac.new(key.encode("utf-8"), msg=msg_b, digestmod=hashlib.sha256)

    # SHA256 encode the key
    expected_signature = "sha256=" + digest.hexdigest()
    logging.error(expected_signature)
    logging.error(request.headers["X-Hub-Signature-256"])
    if not hmac.compare_digest(
        expected_signature, request.headers["X-Hub-Signature-256"]
    ):
        raise HTTPException(
            status_code=HTTP_401_UNAUTHORIZED, detail=AUTH_REQ, headers={}
        )
    return True


# Validate the majority of the requests from devices
def validate_request(device_key: Optional[str] = Security(api_device_key)) -> bool:

    # Check if key is missing
    if device_key is None or not device_key.strip():
        raise HTTPException(
            status_code=HTTP_400_BAD_REQUEST, detail=NO_API_KEY, headers={}
        )

    # 1. Check static fallback keys from /run/secrets/fastAPIConfig (legacy bins + Streamlit)
    if _matches_static_key(device_key):
        return True

    # 2. Check per-device hashed keys in MongoDB (with short TTL cache)
    key_hash = hash_api_key(device_key)
    if _key_cache.contains_valid(key_hash):
        return True

    db = get_auth_db()
    if db is not None:
        record = db.verify_api_key_hash(key_hash)
        if record is not None:
            _key_cache.add(key_hash, config.API_KEY_CACHE_TTL_SECONDS)
            return True

    raise HTTPException(
        status_code=HTTP_401_UNAUTHORIZED, detail=AUTH_REQ, headers={}
    )


_SAFE_MEDIA_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def resolve_safe_media_path(storage_dir: str, device_id: str, file_name: str) -> Path:
    """Validate device_id and file_name and resolve strictly inside storage_dir."""
    if (
        not isinstance(device_id, str)
        or not isinstance(file_name, str)
        or not _SAFE_MEDIA_SEGMENT_RE.fullmatch(device_id)
        or not _SAFE_MEDIA_SEGMENT_RE.fullmatch(file_name)
        or ".." in device_id
        or ".." in file_name
    ):
        raise HTTPException(
            status_code=HTTP_400_BAD_REQUEST,
            detail="Invalid device ID or filename.",
        )

    root = Path(storage_dir).resolve()
    device_root = (root / device_id).resolve()
    candidate = (device_root / file_name).resolve()

    if (
        device_root.parent != root
        or candidate.parent != device_root
        or not candidate.is_relative_to(root)
    ):
        raise HTTPException(
            status_code=HTTP_400_BAD_REQUEST,
            detail="Invalid device ID or filename.",
        )

    return candidate
