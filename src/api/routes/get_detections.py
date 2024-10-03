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
    # Load text file , get the first number in each line
    det_indices = []
    with open(file_name, "r") as file:
        while line := file.readline():
            det_indices.append(line.split()[0])

    return {"status": True, "detections": det_indices}
