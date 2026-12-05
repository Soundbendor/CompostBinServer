from datetime import datetime, timezone
import logging
import secrets
from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from src.core import security
from src.core.database.db_driver import hash_api_key
from src.models.api_key import EnrollRequest, EnrollResponse
from src.services.balena_auth import BalenaVerificationResult, verify_balena_device

logger = logging.getLogger(__name__)

router = APIRouter()
balena_bearer = HTTPBearer(auto_error=False, scheme_name="OpenBalena device API key")

KEY_PREFIX_TAG = "cbs_"


def get_enroll_db() -> Any:
    db = security.get_auth_db()
    if db is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable for device enrollment.",
        )
    return db


def get_balena_verifier() -> Callable[[str, str], BalenaVerificationResult]:
    return verify_balena_device


@router.post(
    "/enroll",
    response_model=EnrollResponse,
    status_code=status.HTTP_201_CREATED,
    name="enroll device",
    description=(
        "One-time device self-enrollment. Verifies the caller's OpenBalena "
        "BALENA_API_KEY for the given balena_uuid and issues a dedicated "
        "FastAPI device key whose SHA-256 hash is persisted in MongoDB."
    ),
)
def enroll_device(
    payload: EnrollRequest,
    credentials: Optional[HTTPAuthorizationCredentials] = Security(balena_bearer),
    db: Any = Depends(get_enroll_db),
    verifier: Callable[[str, str], BalenaVerificationResult] = Depends(
        get_balena_verifier
    ),
) -> EnrollResponse:
    if (
        credentials is None
        or credentials.scheme.lower() != "bearer"
        or not credentials.credentials.strip()
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing OpenBalena device bearer token.",
        )

    verification = verifier(payload.balena_uuid, credentials.credentials)
    if verification.status == "upstream_error":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=verification.detail
            or "OpenBalena verification service temporarily unavailable.",
        )
    if verification.status != "verified":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=verification.detail or "OpenBalena device verification failed.",
        )

    try:
        already_enrolled = db.has_active_api_key(payload.balena_uuid)
    except Exception as exc:
        logger.error(
            "Database error checking active API key during enrollment (%s).",
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database error during device enrollment.",
        )

    if already_enrolled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Device already has an active API key. Revoke the existing key before re-enrolling.",
        )

    raw_key = f"{KEY_PREFIX_TAG}{secrets.token_urlsafe(32)}"
    key_hash = hash_api_key(raw_key)
    key_prefix = raw_key[:10]
    created_at = datetime.now(timezone.utc)

    created, duplicate = db.create_api_key(
        key_hash=key_hash,
        key_prefix=key_prefix,
        balena_uuid=payload.balena_uuid,
        device_id=payload.deviceID,
        device_name=verification.device_name,
        created_at=created_at,
    )
    if duplicate:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Device already has an active API key. Revoke the existing key before re-enrolling.",
        )
    if not created:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to persist issued device API key.",
        )

    logger.info(
        "Issued device API key prefix=%s for balena_uuid=%s",
        key_prefix,
        payload.balena_uuid[:8],
    )
    return EnrollResponse(
        apiKey=raw_key,
        deviceID=payload.deviceID,
        balena_uuid=payload.balena_uuid,
        key_prefix=key_prefix,
        created_at=created_at,
    )
