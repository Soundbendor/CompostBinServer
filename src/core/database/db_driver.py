import hashlib
import logging
from datetime import datetime, timezone
from typing import Any, List, Optional, Tuple, Union

from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.cursor import Cursor
from pymongo.errors import DuplicateKeyError, OperationFailure, PyMongoError

from src.models.annotation import Annotation
from src.models.compost_scan import CompostScan
from src.models.log_upload import LogUpload

STORAGE_DIR = "/data/"
API_KEYS_COLLECTION = "api_keys"


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


class MongoDriver:
    def __init__(self, client: Optional[Any] = None) -> None:
        if client is not None:
            self.client = client
        else:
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
                            "annotated": len(annotation) > 0,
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

    def get_fleet_scan_summaries(self) -> list[dict]:
        pipeline = [
            {"$match": {"colorImage": {"$exists": True}}},
            {"$sort": {"createdAt": -1}},
            {
                "$group": {
                    "_id": "$deviceID",
                    "scan_count": {"$sum": 1},
                    "latest_scan_at": {"$max": "$createdAt"},
                    "first_scan_at": {"$min": "$createdAt"},
                    "latest_color_image": {"$first": "$colorImage"},
                    "latest_total_weight": {"$first": "$total_weight"},
                    "_balena_uuids": {
                        "$push": {
                            "$cond": [
                                {
                                    "$ne": [
                                        {"$ifNull": ["$balena_uuid", ""]},
                                        "",
                                    ]
                                },
                                "$balena_uuid",
                                "$$REMOVE",
                            ]
                        }
                    },
                }
            },
            {
                "$project": {
                    "_id": 0,
                    "deviceID": "$_id",
                    "scan_count": 1,
                    "latest_scan_at": 1,
                    "first_scan_at": 1,
                    "latest_color_image": 1,
                    "latest_total_weight": 1,
                    "latest_balena_uuid": {"$arrayElemAt": ["$_balena_uuids", 0]},
                }
            },
        ]
        try:
            rows = self.scan_db["compost_entries"].aggregate(pipeline)
            summaries: list[dict] = []
            for row in rows:
                device_id = row.get("deviceID")
                if device_id is None:
                    device_id = row.get("_id")
                if device_id is None:
                    continue
                device_id_str = str(device_id).strip()
                if not device_id_str:
                    continue
                raw_uuid = row.get("latest_balena_uuid")
                latest_uuid = (
                    str(raw_uuid).strip().lower()
                    if raw_uuid is not None and str(raw_uuid).strip()
                    else None
                )
                summaries.append(
                    {
                        "deviceID": device_id_str,
                        "scan_count": int(row.get("scan_count") or 0),
                        "latest_scan_at": row.get("latest_scan_at"),
                        "first_scan_at": row.get("first_scan_at"),
                        "latest_color_image": row.get("latest_color_image"),
                        "latest_total_weight": row.get("latest_total_weight"),
                        "latest_balena_uuid": latest_uuid,
                    }
                )
            return summaries
        except PyMongoError as e:
            logging.error(
                f"Error aggregating fleet scan summaries: {type(e).__name__}"
            )
            raise

    def get_enrolled_devices_by_id(self) -> dict[str, dict]:
        try:
            cursor = self.scan_db[API_KEYS_COLLECTION].find(
                {"revoked": False},
                {
                    "_id": 0,
                    "deviceID": 1,
                    "balena_uuid": 1,
                    "device_name": 1,
                    "last_used_at": 1,
                    "created_at": 1,
                },
            )
            enrolled: dict[str, dict] = {}
            best_sort_ts: dict[str, float] = {}
            for doc in cursor:
                raw_device_id = doc.get("deviceID")
                if raw_device_id is None:
                    continue
                device_id = str(raw_device_id).strip()
                if not device_id:
                    continue
                raw_uuid = doc.get("balena_uuid")
                balena_uuid = (
                    str(raw_uuid).strip().lower()
                    if raw_uuid is not None and str(raw_uuid).strip()
                    else None
                )
                raw_name = doc.get("device_name")
                device_name = (
                    str(raw_name).strip()
                    if raw_name is not None and str(raw_name).strip()
                    else None
                )
                last_used_at = doc.get("last_used_at")
                ref_dt = last_used_at or doc.get("created_at")
                if isinstance(ref_dt, datetime):
                    sort_ts = (
                        ref_dt.replace(tzinfo=timezone.utc).timestamp()
                        if ref_dt.tzinfo is None
                        else ref_dt.astimezone(timezone.utc).timestamp()
                    )
                else:
                    sort_ts = float("-inf")

                if device_id not in enrolled or sort_ts >= best_sort_ts[device_id]:
                    best_sort_ts[device_id] = sort_ts
                    enrolled[device_id] = {
                        "balena_uuid": balena_uuid,
                        "device_name": device_name,
                        "last_used_at": last_used_at,
                    }
            return enrolled
        except PyMongoError as e:
            logging.error(
                f"Error reading enrolled devices: {type(e).__name__}"
            )
            raise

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

    def ensure_api_key_indexes(self) -> bool:
        try:
            collection = self.scan_db[API_KEYS_COLLECTION]
            collection.create_index([("key_hash", ASCENDING)], unique=True)
            collection.create_index(
                [("balena_uuid", ASCENDING)],
                unique=True,
                partialFilterExpression={"revoked": False},
            )
            return True
        except PyMongoError as e:
            logging.error(f"Error creating api_keys indexes: {type(e).__name__}")
            return False

    def has_active_api_key(self, balena_uuid: str) -> bool:
        try:
            doc = self.scan_db[API_KEYS_COLLECTION].find_one(
                {"balena_uuid": balena_uuid, "revoked": False},
                {"_id": 1},
            )
            return doc is not None
        except PyMongoError as e:
            logging.error(f"Error checking active API key: {type(e).__name__}")
            raise

    def create_api_key(
        self,
        *,
        key_hash: str,
        key_prefix: str,
        balena_uuid: str,
        device_id: str,
        device_name: Optional[str] = None,
        created_at: Optional[datetime] = None,
    ) -> Tuple[bool, bool]:
        """
        Insert a hashed device API key record.

        Returns (created, already_exists).
        """
        now_utc = created_at or datetime.now(timezone.utc)
        document = {
            "key_hash": key_hash,
            "key_prefix": key_prefix,
            "balena_uuid": balena_uuid,
            "device_name": device_name,
            "deviceID": device_id,
            "scope": "device",
            "created_at": now_utc,
            "last_used_at": None,
            "revoked": False,
            "revoked_at": None,
        }
        try:
            result = self.scan_db[API_KEYS_COLLECTION].insert_one(document)
            return (bool(result.acknowledged), False)
        except DuplicateKeyError:
            return (False, True)
        except PyMongoError as e:
            logging.error(f"Error inserting API key record: {type(e).__name__}")
            return (False, False)

    def verify_api_key_hash(self, key_hash: str) -> Optional[dict]:
        """
        Return the active API key record matching key_hash, or None.
        """
        try:
            collection = self.scan_db[API_KEYS_COLLECTION]
            record = collection.find_one({"key_hash": key_hash, "revoked": False})
            if record is None:
                return None

            try:
                collection.update_one(
                    {"key_hash": key_hash, "revoked": False},
                    {"$set": {"last_used_at": datetime.now(timezone.utc)}},
                )
            except PyMongoError:
                pass
            return record
        except PyMongoError as e:
            logging.error(f"Error verifying API key hash: {type(e).__name__}")
            return None

    def revoke_api_keys_for_balena_uuid(self, balena_uuid: str) -> int:
        """
        Revoke all active keys for a given balena_uuid. Returns modified count.
        """
        try:
            result = self.scan_db[API_KEYS_COLLECTION].update_many(
                {"balena_uuid": balena_uuid, "revoked": False},
                {
                    "$set": {
                        "revoked": True,
                        "revoked_at": datetime.now(timezone.utc),
                    }
                },
            )
            return int(result.modified_count)
        except PyMongoError as e:
            logging.error(f"Error revoking API keys: {type(e).__name__}")
            return 0
