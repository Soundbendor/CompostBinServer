from typing import Annotated

from fastapi import APIRouter, Form

from src.models.compost_scan import CompostScan

router = APIRouter()

def build_compost_scan(**kwargs) -> CompostScan:
    # TODO - Finish listing out args
    # TODO - How do we pass fields into this?
    return CompostScan
        colorImage = kwargs['colorImage']
        depthImage = kwargs['depthImage']
        heatmapImage = kwargs['heatmapImage']
        topologyMap = kwargs['topologyMap']
        voiceRecording = kwargs['voiceRecording']
        
    )

@router.post(
    "/api/model/detect",
    description="Send data from Jetson device to database",
)

# TODD - Can we transmit a Pydantic model or some other wrapper in our on-device post request?
async def Send_Data(
    colorImageLink: Annotated[str, Form()],
    depthImageLink: Annotated[str, Form()],
    heatmapImageLink: Annotated[str, Form()],
    depthFileLink: Annotated[str, Form()],
    downsampledAudioLink: Annotated[str, Form()],
    weight: Annotated[float, Form()],
    temperature: Annotated[float, Form()],
    pressure: Annotated[float, Form()],
    humidity: Annotated[float, Form()],
    iaq: Annotated[float, Form()],
    co2_eq: Annotated[float, Form()],
    bvoc_eq: Annotated[float, Form()],
    transcription: Annotated[str, Form()],
    api_key: str = Security(get_api_key),
):
    # TODO: Connect to MongoDB
    print(colorImageLink)
    print(depthImageLink)
    print(heatmapImageLink)
    print(depthFileLink)
    print(downsampledAudioLink)
    print(weight)
    print(temperature)
    print(pressure)
    print(humidity)
    print(iaq)
    print(co2_eq)
    print(bvoc_eq)
    print(transcription)
    return {"status": True}
