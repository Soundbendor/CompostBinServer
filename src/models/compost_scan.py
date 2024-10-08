from typing import Annotated

from pydantic import BaseModel


class CompostScan(BaseModel):
    colorImage: Annotated[str, "File Path"]
    depthImage: Annotated[str, "File Path"]
    heatmapImage: Annotated[str, "File Path"]
    topologyMap: Annotated[str, "File Path"]
    # segmentImage: Annotated[str, "File Path"]
    # segmentResults: Annotated[str, "File Path"]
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
