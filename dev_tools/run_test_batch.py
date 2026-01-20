import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
import os
import logging
from tqdm import tqdm
from dotenv import load_dotenv
from urllib.parse import unquote
import boto3

# Import Adapters
from src.adapters import MongoAdapter, CloudStorageScout, GeminiAdapter, RAGRepairAgent
from src.core import Pipeline

# --- CONFIG ---
TEST_CSV = "testing.csv"
# --------------

load_dotenv()
logging.basicConfig(level=logging.ERROR)

def get_s3_client():
    return boto3.client(
        's3',
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY")
    )

def convert_to_s3_uri(url):
    """ Converts HTTP S3 links to s3:// format for boto3 """
    if not url: return ""
    if "s3.amazonaws.com" in url or "s3.ap-south-1.amazonaws.com" in url:
        clean = url.replace("https://", "").replace("http://", "")
        parts = clean.split("/", 1)
        if len(parts) < 2: return url
        host, key = parts[0], parts[1]
        bucket = host.split(".s3")[0]
        return f"s3://{bucket}/{unquote(key)}"
    return url

def custom_s3_fetcher(url, return_file_bytes=True):
    try:
        if url.startswith("s3://"):
            parts = url.replace("s3://", "").split("/", 1)
            bucket, key = parts[0], parts[1]
            s3 = get_s3_client()
            response = s3.get_object(Bucket=bucket, Key=key)
            return None, None, response['Body'].read(), None
    except Exception:
        return None, None, None, None
    return None, None, None, None

def run_test():
    if not os.path.exists(TEST_CSV):
        print(f"❌ {TEST_CSV} not found. Run prepare_test_set.py first.")
        return

    print("🚀 Initializing Pipeline...")
    scout = CloudStorageScout(s3_fetcher=custom_s3_fetcher)
    db = MongoAdapter(os.getenv("MONGO_URI"), "hotel_invoice_db", "poc_prod_invoices")
    
    # Use PRO model for best accuracy
    llm = GeminiAdapter(os.getenv("GEMINI_API_KEY"), model_name="gemini-2.5-flash")
    rag = RAGRepairAgent("vector_store.faiss", "metadata.pkl", "all-MiniLM-L6-v2", os.getenv("GEMINI_API_KEY"))
    
    pipeline = Pipeline(db, scout, llm, rag)

    df = pd.read_csv(TEST_CSV)
    print(f"🎯 Processing {len(df)} files from {TEST_CSV}...")
    
    success = 0
    
    for _, row in tqdm(df.iterrows(), total=len(df)):
        filename = row['filename']
        raw_url = row['source_link']
        
        # Fix URL
        optimized_url = convert_to_s3_uri(raw_url)
        mongo_id = f"job_{filename}"
        
        # Run Pipeline
        record = {"_id": mongo_id, "attachment_url": optimized_url}
        try:
            if pipeline.run(record):
                success += 1
        except Exception as e:
            pass # Skip print to keep progress bar clean

    print("-" * 50)
    print(f"🏁 Processing Complete. Processed: {success}/{len(df)}")
    print("👉 Next Step: Run 'python3 grade_results.py'")

if __name__ == "__main__":
    run_test()