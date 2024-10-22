from pydantic import BaseModel
from typing import Annotated


class CheckForUpdateResults(BaseModel):
    lastUpdateTime: Annotated[str, "Time the last push was made to the firmware repo"]
