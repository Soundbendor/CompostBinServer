import json
from pathlib import Path
from typing import Annotated, Optional

from pydantic import BaseModel, field_validator, model_validator

ALLOWED_SCAN_MEDIA_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".ply"})


class CompostScan(BaseModel):
    colorImage: Annotated[str, "File Path"]
    depthImage: Annotated[str, "File Path"]
    heatmapImage: Annotated[str, "File Path"]
    topologyMap: Annotated[str, "File Path"]
    total_weight: float
    weight_delta: float
    temperature: float
    pressure: float
    humidity: float
    iaq: float
    co2_eq: float
    tvoc: float
    transcription: str
    deviceID: Annotated[str, "rPi Serial Number"]
    commitID: Optional[Annotated[str, "Git Commit version of the current bucket"]]
    balena_uuid: Optional[Annotated[str, "OpenBalena device UUID"]] = None

    @field_validator("colorImage", "depthImage", "heatmapImage", "topologyMap")
    @classmethod
    def validate_scan_media_filename(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or Path(cleaned).suffix.lower() not in ALLOWED_SCAN_MEDIA_EXTENSIONS:
            raise ValueError(
                "Scan media filename must use a supported visual or spatial extension."
            )
        return cleaned

    @model_validator(mode="before")
    @classmethod
    def validate_to_json(cls, value):
        if isinstance(value, str):
            return json.loads(value)
        return value
