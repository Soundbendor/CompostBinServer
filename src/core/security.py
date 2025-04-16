import hashlib
import hmac
import ipaddress
import logging
import os
import secrets
from typing import Optional

import requests
from dotenv import load_dotenv
from fastapi import HTTPException, Request, Security
from fastapi.security.api_key import APIKeyHeader
from starlette.status import HTTP_400_BAD_REQUEST, HTTP_401_UNAUTHORIZED

from src.core import config
from src.core.messages import (
    AUTH_REQ,
    COULD_NOT_GET_HOOK_IP,
    HTTP_500_DETAIL,
    NO_API_KEY,
)

# logger = logging.getLogger("uvicorn.error")
# logger.setLevel(logging.INFO)


api_device_key = APIKeyHeader(
    name="token", auto_error=False, scheme_name="Device access token"
)


# Validate requests from the webhook, this should be used only where the webhook should be able to access
async def validate_webhook_request(request: Request) -> bool:

    # Load api key from environment file
    load_dotenv()
    key = os.getenv("WEBHOOK_KEY")
    if not key:
        raise HTTPException(status_code=500, detail="Failed to load webhook API key.")
    # WARN: is request.body valid?
    msg_b = await request.body()
    hash = hmac.new(key.encode("utf-8"), msg=msg_b, digestmod=hashlib.sha256)

    # SHA256 encode the key
    expected_signature = "sha256=" + hash.hexdigest()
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

    # Check if both keys are null
    if device_key is None:
        raise HTTPException(
            status_code=HTTP_400_BAD_REQUEST, detail=NO_API_KEY, headers={}
        )

    # Check if one of the keys in the list matched the key sent over
    matched = False

    # If the device key was supplied
    if device_key is not None:
        for key in str(config.DEVICE_API_KEYS).split(","):
            if secrets.compare_digest(device_key, key):
                matched = True
                break

    if not matched:
        raise HTTPException(
            status_code=HTTP_401_UNAUTHORIZED, detail=AUTH_REQ, headers={}
        )
    else:
        return True
