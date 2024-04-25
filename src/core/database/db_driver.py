from datetime import datetime
from typing import List, Tuple

from pymongo import MongoClient
from pymongo.cursor import Cursor

from src.models.compost_scan import CompostScan

STORAGE_DIR = "/data/"


class MongoDriver:
    def __init__(self) -> None:
        self.client = MongoClient("mongodb://mongodb", 27017)
        self.db = self.client["compost_bin_dev"]

    # TODO What should this return?
    def insert_scan(self, scan: CompostScan) -> None:
        # TODO - Verify that Pydantic is dumping the model correctly
        self.db["compost_entries"].insert_one(
            scan.model_dump(mode="json").update({"createdAt": datetime.now()})
        )

    def read_scan(self, deviceID: str, timestamp: str) -> Cursor:
        return self.db["compost_entries"].find(
            {"deviceID": int(deviceID)},
            {
                "_id": 0,
                "colorImage": 1,
                "weight_delta": 1,
                "temperature": 1,
                "humidity": 1,
                "iaq": 1,
                "transcription": 1,
            },
        )
