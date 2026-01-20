import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
import pymongo
import os
import boto3
import certifi
import json
from dotenv import load_dotenv

load_dotenv()

# --- CONFIG ---
TEST_CSV = "testing.csv"
DOWNLOAD_DIR = "test_batch_downloads"
JSON_DUMP_FILE = "audit_dump.json"
DB_NAME = "hotel_invoice_db"
COLLECTION_NAME = "poc_prod_invoices"

def get_s3_client():
    return boto3.client(
        's3',
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY")
    )

def download_file(s3_client, s3_url, local_path):
    try:
        if s3_url.startswith("s3://"):
            parts = s3_url.replace("s3://", "").split("/", 1)
            bucket, key = parts[0], parts[1]
            s3_client.download_file(bucket, key, local_path)
            return True
    except Exception as e:
        print(f"    ❌ Download Failed: {e}")
        return False
    return False

def run_inspection():
    # 1. Setup
    if not os.path.exists(TEST_CSV):
        print("❌ testing.csv not found.")
        return

    if not os.path.exists(DOWNLOAD_DIR):
        os.makedirs(DOWNLOAD_DIR)

    print("🔌 Connecting to DB & S3...")
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client[DB_NAME][COLLECTION_NAME]
    s3 = get_s3_client()

    df = pd.read_csv(TEST_CSV)
    print(f"🔍 Inspecting {len(df)} files...\n")
    
    # This dict will hold all the JSON data
    full_audit_dump = {}

    # 2. Iterate
    for _, row in df.iterrows():
        filename = row['filename']
        mongo_id = f"job_{filename}"
        
        doc = collection.find_one({"_id": mongo_id})
        
        if not doc:
            print(f"⚠️  {filename}: Not found in DB")
            continue

        # --- A. PREPARE JSON DATA ---
        entry = {
            "status": doc.get("parser_status"),
            "rag_repair_log": doc.get("rag_repair_log", {}),
            "final_data": doc.get("final_repaired_data", {}),
            "raw_data_before_repair": doc.get("raw_extraction_before_repair", {})
        }
        
        # Add to master dump
        full_audit_dump[filename] = entry

        # --- B. CONSOLE LOGGING (Brief) ---
        repair_log = doc.get("rag_repair_log", {})
        if repair_log:
            print(f"📄 {filename} (REPAIRED)")
            for field, change in repair_log.items():
                print(f"   🔧 {field}: {change.get('original_ocr')} -> {change.get('repaired_by_rag')}")
        else:
            print(f"📄 {filename} (Clean)")

        # --- C. DOWNLOAD PDF ---
        file_url = doc.get("source_file_link") or doc.get("attachment_url")
        if file_url:
            local_path = os.path.join(DOWNLOAD_DIR, filename)
            if not os.path.exists(local_path):
                download_file(s3, file_url, local_path)

    # 3. Save JSON Dump
    dump_path = os.path.join(DOWNLOAD_DIR, JSON_DUMP_FILE)
    with open(dump_path, "w", encoding='utf-8') as f:
        json.dump(full_audit_dump, f, indent=4, default=str)

    print("\n" + "="*50)
    print(f"✅ COMPLETE.")
    print(f"📂 PDFs folder: {DOWNLOAD_DIR}/")
    print(f"📄 Full JSON Dump: {dump_path}")
    print("="*50)

if __name__ == "__main__":
    run_inspection()