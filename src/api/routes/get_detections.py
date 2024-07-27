import pandas as pd
from fastapi import APIRouter, Depends

from src.core import security

router = APIRouter()


@router.get(
    "/get_detections",
    description="Get results file for a given image",
)
def get_detections(
    file_name: str,
    device_id: str,
    authenticated: bool = Depends(security.validate_request),
):
    # path = f"data/{device_id}/{file_name}"
    # Load text file as CSV
    df = pd.read_csv(file_name, header=None, delimiter="\s+")
    print(df)
    return {"status": True, "detections": list(df.iloc[:, 0])}
