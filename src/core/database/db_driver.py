from datetime import datetime
from typing import List

from pymongo import MongoClient
from pymongo.cursor import Cursor

from src.models.compost_scan import CompostScan

STORAGE_DIR = "/data/"


class MongoDriver:
    def __init__(self) -> None:
        self.client = MongoClient("mongodb://mongodb", 27017)
        self.db = self.client["compost_bin_dev"]

    def insert_scan(self, scan: CompostScan) -> None:
        s = scan.model_dump(mode="json")
        s.update({"createdAt": datetime.now(), "lastModified": datetime.now()})
        self.db["compost_entries"].insert_one(s)

    def read_scan(self, deviceID: int, date_filter: str) -> Cursor:
        dt = datetime.strptime(f"{date_filter}T00:00:00", "%Y-%m-%dT%H:%M:%S")
        return self.db["compost_entries"].find(
            {"deviceID": int(deviceID), "createdAt": {"$gte": dt}},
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

    def update_record(
        self, deviceID: int, image_name: str, annotation: List[dict]
    ) -> None:
        self.db["compost_entries"].update_one(
            {"deviceID": int(deviceID), "colorImage": image_name},
            {"$set": {"app_annotation": annotation, "lastModified": datetime.now()}},
        )
