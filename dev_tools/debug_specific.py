import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import os
import boto3
import logging
from dotenv import load_dotenv

# Import your components
from src.adapters import MongoAdapter, CloudStorageScout, GeminiAdapter, RAGRepairAgent
from src.core import Pipeline

# --- 🎯 CONFIGURATION: PUT TARGET FILES HERE ---
TARGET_FILES = [
    "00049de3c6ad76e93559a6b9309c90b1_Mr Abijeet Dash 13440.pdf" 
]

LOCAL_SAVE_DIR = "crosscheck"

# STRICTLY IDENTITY FIELDS ONLY (No Amounts/Dates)
FIELDS_TO_REPAIR = [
    "invoice_hotel_name", 
    "hotel_gst_number", 
    "hotel_address", 
    "state_code"
]
# ------------------------------------------------

logging.basicConfig(level=logging.INFO, format='%(message)s')
load_dotenv()

def get_s3_client():
    return boto3.client(
        's3',
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY")
    )

def custom_s3_fetcher(url, return_file_bytes=True):
    try:
        if url.startswith("s3://"):
            parts = url.replace("s3://", "").split("/", 1)
            bucket, key = parts[0], parts[1]
            s3 = get_s3_client()
            response = s3.get_object(Bucket=bucket, Key=key)
            return None, None, response['Body'].read(), None
    except Exception as e:
        print(f"❌ S3 Read Failed: {e}")
        return None, None, None, None

def find_s3_key_for_filename(bucket_name, filename):
    """
    Fallback: Scans S3 if file not found in DB.
    """
    s3 = get_s3_client()
    paginator = s3.get_paginator('list_objects_v2')
    
    print(f"🔎 File not in DB history. Scanning S3 for: {filename}...")
    
    for page in paginator.paginate(Bucket=bucket_name):
        if "Contents" not in page: continue
        for obj in page['Contents']:
            if obj['Key'].endswith(filename):
                return obj['Key']
    return None

def get_file_url(filename, bucket_name, db_collection):
    """
    Optimization: Checks MongoDB first for the S3 link. 
    Only scans S3 if the file is new/unknown.
    """
    # 1. Check DB (Instant)
    mongo_id = f"job_{filename}"
    doc = db_collection.find_one({"_id": mongo_id})
    
    if doc:
        # Check standard fields for the link
        link = doc.get("source_file_link") or doc.get("attachment_url") or doc.get("file_url")
        if link:
            print(f"⚡ Found URL in DB: {link}")
            return link

    # 2. Fallback to S3 Scan (Slow)
    full_key = find_s3_key_for_filename(bucket_name, filename)
    if full_key:
        return f"s3://{bucket_name}/{full_key}"
    return None

def run_debug_mode():
    bucket_name = os.getenv("S3_BUCKET_NAME")
    if not bucket_name:
        print("❌ Error: S3_BUCKET_NAME missing in .env")
        return

    # Setup Pipeline
    scout = CloudStorageScout(s3_fetcher=custom_s3_fetcher)
    
    # DB Adapter
    db = MongoAdapter(os.getenv("MONGO_URI"), "hotel_invoice_db", "poc_prod_invoices")
    
    # LLM Adapter
    llm = GeminiAdapter(os.getenv("GEMINI_API_KEY"), model_name="gemini-2.5-flash")
    
    # RAG Adapter with Strict Config
    rag = RAGRepairAgent(
        "vector_store.faiss", "metadata.pkl", "all-MiniLM-L6-v2", 
        os.getenv("GEMINI_API_KEY"), FIELDS_TO_REPAIR
    )

    pipeline = Pipeline(db, scout, llm, rag)

    print(f"🚀 Starting Debug Run for {len(TARGET_FILES)} files...")
    print("-" * 50)

    for filename in TARGET_FILES:
        # 1. Get URL (Fast way)
        file_url = get_file_url(filename, bucket_name, db.collection)
        
        if not file_url:
            print(f"❌ Could not find '{filename}' in DB or S3.")
            continue

        mongo_id = f"job_{filename}"

        # 2. Download Local Copy (Optional check)
        if not os.path.exists(LOCAL_SAVE_DIR):
            os.makedirs(LOCAL_SAVE_DIR)
            
        local_path = os.path.join(LOCAL_SAVE_DIR, mongo_id)
        
        # We try to download only if we have a clean key (skip if it's a complicated URL)
        if "s3://" in file_url and not os.path.exists(local_path):
            try:
                parts = file_url.replace("s3://", "").split("/", 1)
                key = parts[1]
                s3 = get_s3_client()
                s3.download_file(bucket_name, key, local_path)
            except: pass

        # 3. Force Run (Bypassing DB check to overwrite previous failure)
        record = {"_id": mongo_id, "attachment_url": file_url}
        
        print(f"\n📄 Processing: {filename}")
        pipeline.run(record)

    print("-" * 50)
    print("✅ Debug Run Complete.")

if __name__ == "__main__":
    run_debug_mode()