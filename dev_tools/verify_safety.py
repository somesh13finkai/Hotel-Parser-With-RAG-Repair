import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pymongo
import os
import certifi
from dotenv import load_dotenv

load_dotenv()

def verify():
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client["hotel_invoice_db"]["poc_prod_invoices"]
    
    # The files you just ran
    targets = ["job_NH93031351209434.pdf", "job_NH98075370660166.pdf", "job_NH92202370985484.pdf"]

    print(f"{'FILENAME':<30} | {'REPAIRED FIELDS (Should be ID only)':<40} | {'TOTAL AMT'}")
    print("-" * 90)

    for doc_id in targets:
        doc = collection.find_one({"_id": doc_id})
        if not doc: continue
        
        # 1. Check what RAG touched
        log = doc.get("rag_repair_log", {})
        repaired_keys = list(log.keys())
        
        # 2. Check the final amount
        amt = doc.get("final_repaired_data", {}).get("total_amount")
        
        # 3. Validation Logic
        bad_fields = [k for k in repaired_keys if "amount" in k or "date" in k or "number" in k and "gst" not in k]
        
        status = "✅ SAFE" if not bad_fields else f"❌ DANGER: {bad_fields}"
        
        print(f"{doc_id.replace('job_', ''):<30} | {str(repaired_keys):<40} | {amt}")
        if bad_fields:
            print(f"   >>> ALERT: RAG modified forbidden fields: {bad_fields}")

if __name__ == "__main__":
    verify()