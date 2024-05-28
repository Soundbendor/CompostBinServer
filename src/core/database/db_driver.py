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
        self.scan_db = self.client["compost_bin_dev"]
        self.log_db = self.client["compost_bin_logs"]

    def insert_scan(self, scan: CompostScan) -> None:
        s = scan.model_dump(mode="json")
        s.update({"createdAt": datetime.now(), "lastModified": datetime.now()})
        self.scan_db["compost_entries"].insert_one(s)

    def update_record(
        self, deviceID: str, image_name: str, annotation: List[dict]
    ) -> None:
        self.scan_db["compost_entries"].update_one(
            {"deviceID": deviceID, "colorImage": image_name},
            {"$set": {"app_annotation": annotation, "lastModified": datetime.now()}},
        )
    
    def insert_log(self, deviceID: str, log: str) -> None:
        doc = {
            "log": log,
            "createdAt": datetime.now(), 
            "lastModified": datetime.now()
            }

        # Upload the log to a collection with the corresponding deviceID
        self.log_db[deviceID].insert_one(doc)
