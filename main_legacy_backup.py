

import os
import boto3
import logging
from tqdm import tqdm
from dotenv import load_dotenv

# Import your Architecture Components
from src.adapters import MongoAdapter, CloudStorageScout, GeminiAdapter, RAGRepairAgent
from src.core import Pipeline

# --- CONFIGURATION ---------------------------------------------------------
BATCH_LIMIT = 50            
PREFIX_FILTER = ""         
LOCAL_SAVE_DIR = "crosscheck"

FIELDS_TO_REPAIR = [
    "invoice_hotel_name", 
    "hotel_gst_number", 
    "hotel_address", 
    "state_code"
]
# ---------------------------------------------------------------------------

logging.basicConfig(level=logging.INFO, format='%(message)s')
logger = logging.getLogger(__name__)

load_dotenv()

# --- 1. S3 UTILITIES ---
def get_s3_client():
    return boto3.client(
        's3',
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY")
    )

def list_s3_files(bucket_name, prefix="", limit=10):
    s3 = get_s3_client()
    paginator = s3.get_paginator('list_objects_v2')
    file_urls = []
    
    print(f"🕵️‍♀️ Crawling S3 Bucket: {bucket_name}...")
    for page in paginator.paginate(Bucket=bucket_name, Prefix=prefix):
        if "Contents" not in page: continue
        for obj in page['Contents']:
            key = obj['Key']
            if key.lower().endswith('.pdf'):
                file_urls.append(f"s3://{bucket_name}/{key}")
                if len(file_urls) >= limit: return file_urls
    return file_urls

def custom_s3_fetcher(url, return_file_bytes=True):
    try:
        parts = url.replace("s3://", "").split("/", 1)
        bucket, key = parts[0], parts[1]
        s3 = get_s3_client()
        response = s3.get_object(Bucket=bucket, Key=key)
        return None, None, response['Body'].read(), None
    except Exception as e:
        logger.error(f"❌ S3 Read Failed: {e}")
        return None, None, None, None

# --- 2. SETUP PIPELINE ---
scout_layer = CloudStorageScout(s3_fetcher=custom_s3_fetcher) 
db_layer = MongoAdapter(
    uri=os.getenv("MONGO_URI"), 
    db_name="hotel_invoice_db",          
    collection_name="poc_prod_invoices"
)
llm_layer = GeminiAdapter(
    api_key=os.getenv("GEMINI_API_KEY"), 
    model_name="gemini-2.5-flash"
)
rag_layer = RAGRepairAgent(
    vector_db_path="vector_store.faiss",
    metadata_path="metadata.pkl",
    embedding_model_name="all-MiniLM-L6-v2",
    gemini_key=os.getenv("GEMINI_API_KEY"),
    repair_fields=FIELDS_TO_REPAIR
)

pipeline = Pipeline(db_layer, scout_layer, llm_layer, rag_layer)

# --- 3. MAIN EXECUTION ---
def run_auto_crawler_and_download():
    bucket_name = os.getenv("S3_BUCKET_NAME")
    if not bucket_name:
        print("❌ Error: S3_BUCKET_NAME missing in .env")
        return

    if not os.path.exists(LOCAL_SAVE_DIR):
        os.makedirs(LOCAL_SAVE_DIR)
        print(f"📁 Created local directory: {LOCAL_SAVE_DIR}/")

    target_files = list_s3_files(bucket_name, prefix=PREFIX_FILTER, limit=BATCH_LIMIT)
    if not target_files:
        print("⚠️ No PDF files found.")
        return

    print(f"🚀 Processing {len(target_files)} files...")
    print("-" * 50)

    s3_client = get_s3_client()
    success_count = 0

    for file_url in tqdm(target_files, desc="Processing"):
        filename = file_url.split("/")[-1]
        mongo_id = f"job_{filename}"
        
        # Check DB to skip if done
        if db_layer.collection.find_one({"_id": mongo_id, "parser_status": "PARSED"}):
             # print(f"⏩ Skipping {filename}")
             continue

        # Download Locally
        local_path = os.path.join(LOCAL_SAVE_DIR, f"{mongo_id}") 
        try:
            parts = file_url.replace("s3://", "").split("/", 1)
            bucket, key = parts[0], parts[1]
            s3_client.download_file(bucket, key, local_path)
        except Exception as e:
            print(f"❌ Failed to download {filename}: {e}")

        # Run Pipeline
        record = {"_id": mongo_id, "attachment_url": file_url}
        try:
            if pipeline.run(record): success_count += 1
        except KeyboardInterrupt:
            break
        except Exception as e:
            print(f"❌ Pipeline Error: {e}")

    print("-" * 50)
    print(f"🏁 Finished. Success: {success_count}")

if __name__ == "__main__":
    run_auto_crawler_and_download()






