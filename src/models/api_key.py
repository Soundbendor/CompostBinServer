from datetime import datetime
import re

from pydantic import BaseModel, Field, field_validator

_BALENA_UUID_RE = re.compile(r"^[a-fA-F0-9]{16,64}$")
_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class EnrollRequest(BaseModel):
    balena_uuid: str = Field(
        ...,
        description="OpenBalena device UUID injected via BALENA_DEVICE_UUID.",
    )
    deviceID: str = Field(
        ...,
        description="Raspberry Pi hardware device identifier (CPU serial).",
    )

    @field_validator("balena_uuid")
    @classmethod
    def validate_balena_uuid(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not _BALENA_UUID_RE.match(normalized):
            raise ValueError(
                "balena_uuid must be a 16-64 character hexadecimal identifier."
            )
        return normalized

    @field_validator("deviceID")
    @classmethod
    def validate_device_id(cls, value: str) -> str:
        normalized = value.strip()
        if not _DEVICE_ID_RE.match(normalized):
            raise ValueError(
                "deviceID must contain only alphanumeric characters, hyphens, or underscores."
            )
        return normalized


class EnrollResponse(BaseModel):
    apiKey: str
    deviceID: str
    balena_uuid: str
    key_prefix: str
    created_at: datetime
