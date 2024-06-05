import secrets
from typing import Optional
import ipaddress
import requests
import logging

# logger = logging.getLogger("uvicorn.error")
# logger.setLevel(logging.INFO)

from fastapi import HTTPException, Security, Request
from fastapi.security.api_key import APIKeyHeader
from starlette.status import HTTP_400_BAD_REQUEST, HTTP_401_UNAUTHORIZED

from src.core import config
from src.core.messages import AUTH_REQ, NO_API_KEY, COULD_NOT_GET_HOOK_IP

api_device_key = APIKeyHeader(name="token", auto_error=False, scheme_name="Device access token")


# Validate requests from the webhook, this should be used only where the webhook should be able to access
def validate_webhook_request(
    request: Request
) -> bool:

    # Get the source IP of the request
    try:
        srcIp = ipaddress.ip_address(request.client.host)
    except ValueError:
        raise HTTPException(
            staus_code=HTTP_400_BAD_REQUEST, detail=COULD_NOT_GET_HOOK_IP, headers={}
        )
    
    # logger.info(srcIp)
    
    # Query github for the list of possible subnets a webhook could come from
    response = requests.get("https://api.github.com/meta").json()
    for validSubnets in response["hooks"]:
        # logger.info(validSubnets)
        if srcIp in ipaddress.ip_network(validSubnets):
            return True
    else:
        raise HTTPException(
            status_code=HTTP_401_UNAUTHORIZED, detail=AUTH_REQ, headers={}
        )


# Validate the majority of the requests from devices
def validate_request(
        device_key: Optional[str] = Security(api_device_key)
    ) -> bool:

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
