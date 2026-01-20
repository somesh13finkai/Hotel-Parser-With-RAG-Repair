import os
import logging
import concurrent.futures
from tqdm import tqdm
from dotenv import load_dotenv
import boto3
import pymongo
import certifi

# Import your components
from src.adapters import MongoAdapter, CloudStorageScout, GeminiAdapter, RAGRepairAgent
from src.core import Pipeline

# --- CONFIGURATION ---
MAX_WORKERS = 1       # Process 5 invoices at once
BATCH_LIMIT = 40      # How many files to process in this run (Safety limit)
S3_PREFIX = ""        # Optional: If files are in a subfolder like "2024/Jan/"

load_dotenv()
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger()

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
        logger.error(f"S3 Download Error: {e}")
        return None, None, None, None

def fetch_unprocessed_files_from_s3(bucket_name, db_collection, limit=100):
    """
    Scans S3, checks if file exists in DB. Returns list of new files.
    """
    s3 = get_s3_client()
    paginator = s3.get_paginator('list_objects_v2')
    
    new_records = []
    count = 0
    
    logger.info(f"🔍 Scanning S3 Bucket: {bucket_name}...")
    
    # Iterate through S3
    for page in paginator.paginate(Bucket=bucket_name, Prefix=S3_PREFIX):
        if "Contents" not in page: continue
        
        for obj in page['Contents']:
            if count >= limit: break
            
            key = obj['Key']
            if not key.lower().endswith(".pdf"): continue # Skip non-PDFs
            
            filename = key.split("/")[-1]
            mongo_id = f"job_{filename}"
            
            # Check DB to see if already processed
            if db_collection.find_one({"_id": mongo_id, "parser_status": "PARSED"}):
                continue # Skip processed files
            
            # Found a new file!
            s3_url = f"s3://{bucket_name}/{key}"
            new_records.append({
                "_id": mongo_id,
                "attachment_url": s3_url
            })
            count += 1
            
        if count >= limit: break
    
    return new_records

def process_single_invoice(record, pipeline):
    """Wrapper function to handle errors for a single file"""
    try:
        # Run the pipeline
        result = pipeline.run(record)
        if result:
            return "SUCCESS"
        return "FAILED"
    except Exception as e:
        logger.error(f"❌ CRITICAL FAILURE on {record.get('_id')}: {e}")
        return "ERROR"

def main():
    # 1. Initialize Infrastructure
    logger.info("🚀 Starting Production Pipeline...")
    
    bucket_name = os.getenv("S3_BUCKET_NAME")
    db = MongoAdapter(os.getenv("MONGO_URI"), "hotel_invoice_db", "poc_prod_invoices")
    scout = CloudStorageScout(s3_fetcher=custom_s3_fetcher)
    
    # UPGRADE: Using the new Gemini 2.0 Flash (Faster/Cheaper)
    # Ensure you updated src/adapters/llm.py to use google-genai SDK first!
    llm = GeminiAdapter(os.getenv("GEMINI_API_KEY"), model_name="gemini-2.0-flash")
    
    rag = RAGRepairAgent(
    "rag_artifacts",  # <--- Just the folder name
    "all-MiniLM-L6-v2", 
    os.getenv("GEMINI_API_KEY")
)

    pipeline = Pipeline(db, scout, llm, rag)

    # 2. Fetch Pending Jobs
    logger.info("📥 Fetching pending invoices from S3...")
    records = fetch_unprocessed_files_from_s3(bucket_name, db.collection, limit=BATCH_LIMIT)
    
    if not records:
        logger.info("✅ No new files to process. System is up to date.")
        return

    logger.info(f"🔥 Processing {len(records)} invoices with {MAX_WORKERS} workers...")

    # 3. Parallel Execution
    success_count = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        # Submit all jobs
        futures = {executor.submit(process_single_invoice, rec, pipeline): rec for rec in records}
        
        # Track progress
        for future in tqdm(concurrent.futures.as_completed(futures), total=len(records)):
            status = future.result()
            if status == "SUCCESS":
                success_count += 1

    logger.info(f"✅ Batch Complete. Successfully processed: {success_count}/{len(records)}")

if __name__ == "__main__":
    main()