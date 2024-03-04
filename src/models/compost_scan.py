from typing import Annotated

from pydantic import BaseModel


class CompostScan(BaseModel):
    colorImage: Annotated[str, "S3 URI"]
    depthImage: Annotated[str, "S3 URI"]
    heatmapImage: Annotated[str, "S3 URI"]
    topologyMap: Annotated[str, "S3 URI"]
    voiceRecording: Annotated[str, "S3 URI"]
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
    deviceID: int
