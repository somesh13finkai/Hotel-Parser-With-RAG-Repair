import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pymongo
import os
import certifi
from dotenv import load_dotenv
from tabulate import tabulate # pip install tabulate (Optional, but looks nice) or standard print

# If you don't want to install tabulate, standard formatting works too.
load_dotenv()

MONGO_URI = os.getenv("MONGO_URI")
DB_NAME = "hotel_invoice_db"
COLLECTION_NAME = "poc_prod_invoices"

def view_dashboard():
    client = pymongo.MongoClient(MONGO_URI, tlsCAFile=certifi.where())
    collection = client[DB_NAME][COLLECTION_NAME]

    # 1. Stats Overview
    total = collection.count_documents({})
    parsed = collection.count_documents({"parser_status": "PARSED"})
    flagged = collection.count_documents({"parser_status": "NEEDS_REVIEW"})
    
    print("\n" + "="*60)
    print(f"📊 PRODUCTION DASHBOARD")
    print("="*60)
    print(f"Total Invoices processed : {total}")
    print(f"✅ Auto-Approved (PARSED) : {parsed}")
    print(f"🚩 Flagged (NEEDS_REVIEW) : {flagged}")
    print("-" * 60)

    # 2. List the Flagged Items
    print("\n🚨 FLAGGED INVOICES (Action Required):")
    print(f"{'Filename':<40} | {'Total':<10} | {'Reason'}")
    print("-" * 100)
    
    flagged_cursor = collection.find({"parser_status": "NEEDS_REVIEW"})
    for doc in flagged_cursor:
        filename = doc["_id"].replace("job_", "")[:38] + ".." # Truncate for display
        data = doc.get("final_repaired_data", {})
        total = data.get("total_amount", 0.0)
        reasons = doc.get("review_reasons", [])
        
        reason_str = ", ".join(reasons)
        print(f"{filename:<40} | {total:<10} | {reason_str}")

    # 3. List a few Good Items
    print("\n✅ RECENTLY APPROVED:")
    print(f"{'Filename':<40} | {'Total':<10} | {'Hotel Name'}")
    print("-" * 100)
    
    good_cursor = collection.find({"parser_status": "PARSED"}).limit(5).sort("_id", -1)
    for doc in good_cursor:
        filename = doc["_id"].replace("job_", "")[:38] + ".."
        data = doc.get("final_repaired_data", {})
        total = data.get("total_amount", 0.0)
        name = data.get("invoice_hotel_name", "Unknown")[:30]
        
        print(f"{filename:<40} | {total:<10} | {name}")

if __name__ == "__main__":
    view_dashboard()