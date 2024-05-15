from datetime import datetime
from typing import List

from pymongo import MongoClient
from pymongo.cursor import Cursor

from src.models.compost_scan import CompostScan

STORAGE_DIR = "/data/"


class MongoDriver:
    def __init__(self) -> None:

        # Load username and password from file
        # with open("/run/secrets/mongoUsername", 'r') as file:
        #     username = file.read().strip()

        # with open("/run/secrets/mongoPassword", 'r') as file:
        #     password = file.read().strip()

        # self.client = MongoClient(f"mongodb://{username}:{password}@mongodb", 27017)
        self.client = MongoClient(f"mongodb://mongodb", 27017)
        self.db = self.client["compost_bin_dev"]

    def insert_scan(self, scan: CompostScan) -> None:
        s = scan.model_dump(mode="json")
        s.update({"createdAt": datetime.now(), "lastModified": datetime.now()})
        self.db["compost_entries"].insert_one(s)

    def update_record(
        self, deviceID: str, image_name: str, annotation: List[dict]
    ) -> None:
        self.db["compost_entries"].update_one(
            {"deviceID": deviceID, "colorImage": image_name},
            {"$set": {"app_annotation": annotation, "lastModified": datetime.now()}},
        )
