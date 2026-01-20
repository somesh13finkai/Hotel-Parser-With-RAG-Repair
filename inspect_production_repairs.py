import pymongo
import os
import certifi
import json
from dotenv import load_dotenv

load_dotenv()

def inspect_repairs():
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client["hotel_invoice_db"]["poc_prod_invoices"]

    # Find documents where RAG actually did something
    # (rag_repair_log is not empty)
    cursor = collection.find({"rag_repair_log": {"$ne": {}}}).sort("_id", -1).limit(5)

    print(f"\n🔍 Inspecting last 5 RAG Repairs...\n")

    for doc in cursor:
        filename = doc["_id"].replace("job_", "")
        repair_log = doc.get("rag_repair_log", {})
        
        print(f"📄 FILE: {filename}")
        print("-" * 60)
        
        # Show the specific changes
        for field, change in repair_log.items():
            original = change.get('original_ocr', 'N/A')
            final = change.get('repaired_by_rag', 'N/A')
            print(f"   🔧 {field.upper()}:")
            print(f"      🔴 OCR Read : '{original}'")
            print(f"      🟢 RAG Fixed: '{final}'")
        
        print("-" * 60 + "\n")

if __name__ == "__main__":
    inspect_repairs()