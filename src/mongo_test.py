from pymongo import MongoClient

client = MongoClient("localhost", 27017)
db = client.test
print(db.my_collelection.insert_one({"Stephanie": "Poole"}).inserted_id)
