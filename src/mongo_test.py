from pymongo import MongoClient

client = MongoClient("mongodb://172.18.0.2", 27017)
db = client.test
print(
    db.my_collelection.insert_one(
        {"first_name": "Stephanie", "last_name": "Poole"}
    ).inserted_id
)
