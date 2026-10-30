import os
import sys
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from helper.database.connect_to_mongo import connect_to_mongodb

DB_NAME = "exp_data_base"        # database name
COLLECTION_NAME = "exp_data"     # collection name


def create_exp_collection():
    client = connect_to_mongodb()
    if client is None:
        print("Could not connect to MongoDB.")
        return

    db = client[DB_NAME]

    # Create the collection only if it doesn't exist yet
    if COLLECTION_NAME in db.list_collection_names():
        print(f"Collection '{COLLECTION_NAME}' already exists in '{DB_NAME}'.")
    else:
        db.create_collection(COLLECTION_NAME)
        print(f"Collection '{COLLECTION_NAME}' created in database '{DB_NAME}'.")

    print("Collections now in DB:", db.list_collection_names())
    client.close()


if __name__ == "__main__":
    create_exp_collection()