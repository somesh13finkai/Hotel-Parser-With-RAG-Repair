import pymongo
import os
import certifi
from dotenv import load_dotenv

load_dotenv()

def clean():
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client["hotel_invoice_db"]["poc_prod_invoices"]
    
    # Delete only the failed ones
    result = collection.delete_many({"parser_status": "AI_PARSER_FAILED"})
    print(f"🗑️  Deleted {result.deleted_count} failed records.")

if __name__ == "__main__":
    clean()