import json
from typing import Annotated, Optional

from pydantic import BaseModel, model_validator


class CompostScan(BaseModel):
    colorImage: Annotated[str, "File Path"]
    depthImage: Annotated[str, "File Path"]
    heatmapImage: Annotated[str, "File Path"]
    topologyMap: Annotated[str, "File Path"]
    voiceRecording: Annotated[str, "File Path"]
    total_weight: float
    weight_delta: float
    temperature: float
    pressure: float
    humidity: float
    iaq: float
    co2_eq: float
    tvoc: float
    transcription: str
    userTrigger: bool
    deviceID: Annotated[str, "rPi Serial Number"]
    commitID: Optional[Annotated[str, "Git Commit version of the current bucket"]]
    balena_uuid: Optional[Annotated[str, "OpenBalena device UUID"]] = None

    @model_validator(mode="before")
    @classmethod
    def validate_to_json(cls, value):
        if isinstance(value, str):
            return cls(**json.loads(value))
        return value
