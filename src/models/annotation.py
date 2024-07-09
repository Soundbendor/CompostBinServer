from typing import List

from pydantic import BaseModel


class Annotation(BaseModel):
    object_name: str
    xy_coord_list: list[list[float]]
