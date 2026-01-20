import os
import csv
import json
import logging
import concurrent.futures
from tqdm import tqdm
from dotenv import load_dotenv
import boto3
import sys

# Ensure src can be imported
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from src.adapters import MongoAdapter, CloudStorageScout, GeminiAdapter, RAGRepairAgent
from src.core import Pipeline

# --- CONFIGURATION ---
INPUT_CSV = "failed_invoice_links.csv"
MONGO_DB_NAME = "hotel_invoice_db"
MONGO_COLLECTION = "test_results_500"
OUTPUT_JSON = "test_results_500.json"
MAX_WORKERS = 5
BATCH_LIMIT = 500  # Set high to process full CSV if needed

load_dotenv()
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger()

# --- S3 HELPERS (Copied from main.py to ensure consistent access) ---
def get_s3_client():
    return boto3.client(
        's3',
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY")
    )

def custom_s3_fetcher(url, return_file_bytes=True):
    try:
        # Convert HTTPS S3 URLs to s3:// format if needed
        # URL format: https://{bucket}.s3.{region}.amazonaws.com/{key}
        if url.startswith("https://") and ".s3." in url and ".amazonaws.com/" in url:
             parts = url.replace("https://", "").split("/", 1)
             domain_parts = parts[0].split(".s3.")
             bucket = domain_parts[0]
             key = parts[1]
             # Reconstruct as s3:// for consistency if needed, strictly speaking get_object needs bucket/key
             # But let's just use bucket/key directly
             
             logger.info(f"DEBUG: Scraped Bucket: {bucket}, Key: {key}")
             try:
                 s3 = get_s3_client()
                 response = s3.get_object(Bucket=bucket, Key=key)
                 data = response['Body'].read()
                 logger.info(f"DEBUG: Downloaded {len(data)} bytes from S3")
                 return None, None, data, None
             except Exception as inner_e:
                 logger.error(f"DEBUG: S3 get_object failed: {inner_e}")
                 return None, None, None, None

        if url.startswith("s3://"):
            parts = url.replace("s3://", "").split("/", 1)
            bucket, key = parts[0], parts[1]
            s3 = get_s3_client()
            response = s3.get_object(Bucket=bucket, Key=key)
            return None, None, response['Body'].read(), None
            
        return None, None, None, None
    except Exception as e:
        logger.error(f"S3 Download Error for {url}: {e}")
        return None, None, None, None

def process_single_invoice(record, pipeline):
    """Wrapper function to handle errors for a single file"""
    try:
        # Run the pipeline
        result = pipeline.run(record)
        if result:
            return "SUCCESS", result
        return "FAILED", None
    except Exception as e:
        logger.error(f"❌ CRITICAL FAILURE on {record.get('_id')}: {e}")
        return "ERROR", None

def main():
    logger.info("🚀 Starting Test Batch Script...")

    # 1. Initialize Infrastructure
    if not os.getenv("MONGO_URI"):
        logger.error("❌ MONGO_URI not found in environment variables.")
        return

    db = MongoAdapter(os.getenv("MONGO_URI"), MONGO_DB_NAME, MONGO_COLLECTION)
    
    # Initialize Scout with our smart fetcher that handles the HTTPS S3 links
    scout = CloudStorageScout(s3_fetcher=custom_s3_fetcher)
    
    llm = GeminiAdapter(os.getenv("GEMINI_API_KEY"), model_name="gemini-2.0-flash")
    
    rag = RAGRepairAgent(
        "rag_artifacts",
        "all-MiniLM-L6-v2", 
        os.getenv("GEMINI_API_KEY")
    )

    pipeline = Pipeline(db, scout, llm, rag)

    # 2. Read CSV Records
    records = []
    logger.info(f"📂 Reading CSV: {INPUT_CSV}")
    
    csv_path = os.path.join(os.path.dirname(__file__), '..', INPUT_CSV)
    if not os.path.exists(csv_path):
         logger.error(f"❌ Input CSV not found at: {csv_path}")
         return

    with open(csv_path, mode='r', encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        for row in reader:
            if len(records) >= BATCH_LIMIT:
                break
            
            url = row.get("attachment_url", "").strip()
            if not url:
                continue

            # Generate ID from filename or url
            filename = url.split("/")[-1]
            mongo_id = f"test_{filename}"

            # Convert to s3:// format if needed to trigger s3_fetcher in CloudStorageScout
            # CloudStorageScout only tries s3_fetcher if protocol is NOT http/https OR if it falls through.
            # But the logic there is `if http... elif s3...`. So http links never use s3 fetcher.
            if url.startswith("https://") and ".s3." in url and ".amazonaws.com/" in url:
                 parts = url.replace("https://", "").split("/", 1)
                 domain_parts = parts[0].split(".s3.")
                 bucket = domain_parts[0]
                 key = parts[1]
                 url = f"s3://{bucket}/{key}"

            records.append({
                "_id": mongo_id,
                "attachment_url": url,
                "csv_data": row # Keep original data just in case
            })

    logger.info(f"🔥 Found {len(records)} invoices. Starting processing with {MAX_WORKERS} workers...")

    # 3. Parallel Execution
    results_list = []
    success_count = 0
    failure_count = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        # Submit all jobs
        future_to_record = {executor.submit(process_single_invoice, rec, pipeline): rec for rec in records}
        
        for future in tqdm(concurrent.futures.as_completed(future_to_record), total=len(records)):
            rec = future_to_record[future]
            try:
                status, data = future.result()
                rec['_status'] = status
                if status == "SUCCESS":
                    success_count += 1
                    # Retrieve the full doc from DB to get all fields including audit logs
                    # Or just use the returned data. db.save_invoice was called inside pipeline.
                    # Let's verify by fetching from DB to ensure we have exactly what was stored.
                    stored_doc = db.collection.find_one({"_id": rec["_id"]})
                    if stored_doc:
                         results_list.append(stored_doc)
                    else:
                         results_list.append(rec) # Should not happen if success
                else:
                    failure_count += 1
                    rec['error'] = "Pipeline returned Failed"
                    results_list.append(rec)
            except Exception as e:
                logger.error(f"Exception processing {rec['_id']}: {e}")
                failure_count += 1
                rec['_status'] = "ERROR"
                rec['error'] = str(e)
                results_list.append(rec)

    # 4. Dump to JSON
    logger.info(f"💾 Saving results to {OUTPUT_JSON}...")
    output_path = os.path.join(os.path.dirname(__file__), '..', OUTPUT_JSON)
    
    # Convert ObjectIds and Datetimes to string for JSON serialization
    json_ready_results = []
    for res in results_list:
        clean_res = res.copy()
        if '_id' in clean_res: clean_res['_id'] = str(clean_res['_id'])
        json_ready_results.append(clean_res)

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(json_ready_results, f, indent=2, default=str)

    logger.info(f"✅ Test Batch Complete.")
    logger.info(f"   Success: {success_count}")
    logger.info(f"   Failed:  {failure_count}")
    logger.info(f"   Output:  {output_path}")

if __name__ == "__main__":
    main()
