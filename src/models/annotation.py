from typing import List, Optional

from pydantic import BaseModel


class Annotation(BaseModel):
    object_name: str
    waste_type: Optional[str]
    xy_coord_list: list[list[float]]
