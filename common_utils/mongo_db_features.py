import pymongo
from datetime import datetime
import pytz
import logging

logger = logging.getLogger(__name__)

def push_to_mongodb(data, mongo_uri, db_name, collection_name):
    try:
        client = pymongo.MongoClient(mongo_uri)
        db = client[db_name]
        collection = db[collection_name]
        
        for doc in data:
            ist = pytz.timezone('Asia/Kolkata')
            doc['inserted_at'] = datetime.now(ist).strftime('%Y-%m-%d %H:%M:%S')
        
        result = collection.insert_many(data)
        logger.info(f"✅ Inserted {len(result.inserted_ids)} docs to Mongo")
        client.close()
        return True
    except Exception as e:
        logger.error(f"❌ Mongo Push Error: {str(e)}")
        return False

def fetch_from_mongodb(mongo_uri, db_name, collection_name, query=None, limit=None):
    try:
        client = pymongo.MongoClient(mongo_uri)
        db = client[db_name]
        collection = db[collection_name]
        
        cursor = collection.find(query or {})
        if limit: cursor = cursor.limit(limit)
        
        documents = list(cursor)
        client.close()
        return documents
    except Exception as e:
        logger.error(f"❌ Mongo Fetch Error: {str(e)}")
        return []

def update_single_mongodb_document(mongo_uri, db_name, collection_name, filter_query, update_data):
    try:
        client = pymongo.MongoClient(mongo_uri)
        db = client[db_name]
        collection = db[collection_name]
        
        if '$set' in update_data:
            update_data['$set']['updated_at'] = datetime.now().isoformat()
        
        result = collection.update_one(filter_query, update_data)
        logger.info(f"✅ Updated Mongo Doc: Modified {result.modified_count}")
        client.close()
        return result.modified_count
    except Exception as e:
        logger.error(f"❌ Mongo Update Error: {str(e)}")
        return 0