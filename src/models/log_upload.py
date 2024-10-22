from typing import Annotated

from pydantic import BaseModel


class LogUpload(BaseModel):
    deviceID: Annotated[str, "rPi Serial Number"]
    log: Annotated[str, "Base64 encoded log"]
