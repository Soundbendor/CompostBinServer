import logging
from datetime import datetime
from typing import List, Union

from pymongo import DESCENDING, MongoClient
from pymongo.cursor import Cursor
from pymongo.errors import OperationFailure

from src.models.annotation import Annotation
from src.models.compost_scan import CompostScan
from src.models.log_upload import LogUpload

STORAGE_DIR = "/data/"


class MongoDriver:
    def __init__(self) -> None:

        # Load username and password from file
        with open("/run/secrets/mongoUsername", "r") as file:
            username = file.read().strip()

        with open("/run/secrets/mongoPassword", "r") as file:
            password = file.read().strip()

        self.client = MongoClient(f"mongodb://{username}:{password}@mongodb/", 27017)
        self.scan_db = self.client["compost_bin_dev"]
        self.log_db = self.client["compost_bin_logs"]

    def insert_scan(self, scan: CompostScan) -> bool:
        s = scan.model_dump(mode="json")
        try:
            s.update(
                {
                    "createdAt": datetime.now(),
                    "lastModified": datetime.now(),
                    "annotated": False,
                }
            )
            return self.scan_db["compost_entries"].insert_one(s).acknowledged
        except OperationFailure as e:
            logging.error(f"Database Error: {e}")
            return False

    # TODO: Should this be updating the "annotated" bool as well?
    def update_annotation(
        self, deviceID: str, image_name: str, annotation: List[Annotation]
    ) -> bool:
        try:
            return (
                self.scan_db["compost_entries"]
                .update_one(
                    {"deviceID": deviceID, "colorImage": image_name},
                    {
                        "$set": {
                            "app_annotation": [
                                x.model_dump(mode="json") for x in annotation
                            ],
                            "lastModified": datetime.now(),
                        }
                    },
                )
                .acknowledged
            )
        except OperationFailure:
            return False

    # Update a given entries verbal image transcription with a custom one
    def update_transcription(
        self, deviceID: str, image_name: str, transcription: str
    ) -> bool:
        try:
            return (
                self.scan_db["compost_entries"]
                .update_one(
                    {"deviceID": deviceID, "colorImage": image_name},
                    {
                        "$set": {
                            "hasCustomTranscription": True,
                            "transcription": transcription,
                            "lastModified": datetime.now(),
                        }
                    },
                )
                .acknowledged
            )
        except OperationFailure:
            return False

    def insert_log(self, log: LogUpload) -> bool:
        dumpedLog = log.model_dump(mode="json")
        deviceID = str(dumpedLog["deviceID"])
        del dumpedLog["deviceID"]
        try:
            dumpedLog.update(
                {"createdAt": datetime.now(), "lastModified": datetime.now()}
            )
            # Upload the log to a collection with the corresponding deviceID
            return self.log_db[deviceID].insert_one(dumpedLog).acknowledged
        except OperationFailure:
            return False

    def get_last_detection(self, device_id: str) -> Union[dict, bool]:
        try:
            return self.scan_db["compost_entries"].find_one(
                {"deviceID": device_id}, sort=[("createdAt", DESCENDING)]
            )
        except OperationFailure:
            return False

    def get_devices(self):
        try:
            return self.scan_db["compost_entries"].distinct(
                "deviceID", filter={"colorImage": {"$exists": True}}
            )
        except OperationFailure:
            return False

    def add_seg(self, device_id: str, image_name: str, preds_name: str) -> bool:
        try:
            seg_img_name = "segmentImage_" + image_name.split("_")[1]
            seg_results_name = "labels_" + preds_name.split("_")[1]
            return (
                self.scan_db["compost_entries"]
                .update_one(
                    {"deviceID": device_id, "colorImage": image_name},
                    {
                        "$set": {
                            "segmentImage": seg_img_name,
                            "segmentResults": seg_results_name,
                        }
                    },
                )
                .acknowledged
            )
        except OperationFailure as e:
            logging.error(f"Error on record update: {e}")
            return False

    def push_seg_queue(self, device_id: str, img_name: str) -> bool:
        try:
            return (
                self.scan_db["seg_queue"]
                .insert_one({"device_id": device_id, "img_name": img_name})
                .acknowledged
            )
        except OperationFailure as e:
            logging.error(f"Error on record update: {e}")
            return False

    def pop_seg_queue(self, device_id: str, img_name: str) -> bool:
        try:
            return (
                self.scan_db["seg_queue"]
                .delete_one({"device_id": device_id, "img_name": img_name})
                .acknowledged
            )
        except OperationFailure as e:
            logging.error(f"Error on record update: {e}")
            return False

    def get_seg_queue(self) -> Union[Cursor, bool]:
        try:
            return self.scan_db["seg_queue"].find({})
        except OperationFailure as e:
            logging.error(f"Error on record search: {e}")
            return False
