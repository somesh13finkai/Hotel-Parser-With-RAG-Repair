import pymongo
import os
import certifi
from dotenv import load_dotenv

load_dotenv()

# The specific file causing the hallucination
TARGET_FILE = "RH942206252840_RESELLER_HOTEL_CLOUD_INVOICE_BOOKING.pdf"

def reset():
    print("🔌 Connecting to DB...")
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client["hotel_invoice_db"]["poc_prod_invoices"]

    mongo_id = f"job_{TARGET_FILE}"
    result = collection.delete_one({"_id": mongo_id})
    
    if result.deleted_count > 0:
        print(f"✅ Reset Successful: {TARGET_FILE}")
        print("   (Deleted from DB, ready for re-processing)")
    else:
        print(f"⚠️  File not found in DB: {TARGET_FILE}")

if __name__ == "__main__":
    reset()