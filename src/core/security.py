import secrets
from typing import Optional

from fastapi import HTTPException, Security
from fastapi.security.api_key import APIKeyHeader
from starlette.status import HTTP_400_BAD_REQUEST, HTTP_401_UNAUTHORIZED

from src.core import config
from src.core.messages import AUTH_REQ, NO_API_KEY

# The header name for Github webhooks 'secret' cannot be changed so we need another key
api_device_key = APIKeyHeader(name="token", auto_error=False)
api_github_key = APIKeyHeader(name="secret", auto_error=False)

def validate_request(
        github_key: Optional[str] = Security(api_github_key),
        device_key: Optional[str] = Security(api_device_key)
    ) -> bool:

    # Check if both keys are null
    if device_key is None and github_key is None:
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

    # If the Github key was supplied 
    elif github_key is not None:
        for key in str(config.GITHUB_API_KEYS).split(","):
            if secrets.compare_digest(github_key, key):
                matched = True
                break
        
    if not matched:
        raise HTTPException(
            status_code=HTTP_401_UNAUTHORIZED, detail=AUTH_REQ, headers={}
        )
    else:
        return True
