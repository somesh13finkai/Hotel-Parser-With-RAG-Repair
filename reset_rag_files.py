import pymongo
import os
import certifi
from dotenv import load_dotenv

load_dotenv()

# The 5 specific files we want to re-test
TARGET_FILES = [
    "RH942206252840_RESELLER_HOTEL_CLOUD_INVOICE_BOOKING.pdf",  # The Bhopal/Kolkata Hallucination
    "RH931686192378_RESELLER_HOTEL_CLOUD_INVOICE_BOOKING.pdf",  # HotelCloud Reseller
    "RH921926250660_RESELLER_HOTEL_CLOUD_INVOICE_BOOKING.pdf",  # HotelCloud Reseller
    "RH920086196278_RESELLER_HOTEL_CLOUD_INVOICE_BOOKING.pdf",  # HotelCloud Reseller
    "NH98133393212408_UNREGISTERED_HOTEL_SALE_INCOME.pdf"      # MakeMyTrip Aggregator
]

def reset_db():
    print("🧹 Connecting to DB...")
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client["hotel_invoice_db"]["poc_prod_invoices"]

    print(f"🗑️  Deleting {len(TARGET_FILES)} records to force re-processing...")
    
    deleted_count = 0
    for filename in TARGET_FILES:
        mongo_id = f"job_{filename}"
        result = collection.delete_one({"_id": mongo_id})
        if result.deleted_count > 0:
            print(f"   - Deleted: {filename}")
            deleted_count += 1
        else:
            print(f"   - Not found (Already clean): {filename}")

    print("-" * 50)
    print(f"✅ Reset {deleted_count} files.")
    print("👉 Now run 'python3 main.py' to test the new logic.")

if __name__ == "__main__":
    reset_db()