import pymongo
import os
import certifi
from dotenv import load_dotenv
import json

load_dotenv()

def view_latest():
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client["hotel_invoice_db"]["poc_prod_invoices"]

    # Get the last 10 processed files (most recent first)
    # We filter for files that have a 'parser_status' to avoid grabbing old junk
    cursor = collection.find({"parser_status": {"$exists": True}}).sort("_id", -1).limit(1000)

    print("\n" + "="*120)
    print(f"{'FILENAME':<40} | {'STATUS':<15} | {'DETAILS (Reasons / Repairs)'}")
    print("="*120)

    for doc in cursor:
        filename = doc["_id"].replace("job_", "")
        status = doc.get("parser_status", "UNKNOWN")
        
        info = ""
        
        # 1. If it failed validation
        if status == "NEEDS_REVIEW":
            reasons = doc.get("review_reasons", [])
            info = f"❌ {str(reasons)}"
            
        # 2. If it passed, check if RAG fixed anything
        elif status == "PARSED":
            repair_log = doc.get("rag_repair_log", {})
            if repair_log:
                # Format: "Repaired: field1, field2"
                keys = list(repair_log.keys())
                info = f"🔧 RAG Fixed: {keys}"
            else:
                info = "✅ Perfect Extraction (No Repairs)"

        # Truncate filename for display
        display_name = (filename[:37] + '...') if len(filename) > 37 else filename
        
        print(f"{display_name:<40} | {status:<15} | {info}")

    print("-" * 120 + "\n")

if __name__ == "__main__":
    view_latest()