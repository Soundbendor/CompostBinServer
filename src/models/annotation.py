from typing import Annotated, List

from pydantic import BaseModel


class Annotation(BaseModel):
    object_name: str
    xy_coord_list: List[List[int]]
