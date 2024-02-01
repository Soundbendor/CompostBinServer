from pymongo import MongoClient

from src.models.compost_scan import CompostScan


class MongoDriver:
    def __init__(self) -> None:
        self.client = MongoClient("mongodb://172.18.0.2", 27017)
        self.db = self.client["compost_bin_dev"]

    # TODO What should this return?
    def insert_scan(self, scan: CompostScan) -> None:
        # TODO - Verify that Pydantic is dumping the model correctly
        self.db["compost_entries"].insert_one(scan.model_dump(mode="json"))
