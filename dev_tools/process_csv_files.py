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

# Import Adapters
from src.adapters import MongoAdapter, CloudStorageScout, GeminiAdapter, RAGRepairAgent
from src.core import Pipeline

# --- CONFIGURATION ---------------------------------------------------------
GROUND_TRUTH_CSV = "ground_truth.csv"

# List the specific filenames you want to retry (Copy-pasted from your audit log)
TARGET_FILENAMES = [
    "00024eea2ef9c16f3d4a8969b907f203_00024eea2ef9c16f3d4a8969b907f203_391067.pdf", # Good
    "HHPL3178.pdf", # Bad (Previously Timed out/Zero)
    "00049de3c6ad76e93559a6b9309c90b1_Mr Abijeet Dash 13440.pdf", # Tricky (Aggregator)
    "00010be40e97302e32f7545488749d96_00010be40e97302e32f7545488749d96_414265.pdf" # Good
]

FORCE_RERUN = True # Ensure this is True
# ---------------------------------------------------------------------------

load_dotenv()
logging.basicConfig(level=logging.ERROR)

# --- S3 CLIENT SETUP ---
import boto3
def get_s3_client():
    return boto3.client(
        's3',
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY")
    )

def convert_to_s3_uri(url):
    if not url: return ""
    if "s3.amazonaws.com" in url or "s3.ap-south-1.amazonaws.com" in url:
        clean = url.replace("https://", "").replace("http://", "")
        parts = clean.split("/", 1)
        if len(parts) < 2: return url
        
        host, key = parts[0], parts[1]
        bucket = host.split(".s3")[0]
        key = unquote(key)
        return f"s3://{bucket}/{key}"
    return url

def custom_s3_fetcher(url, return_file_bytes=True):
    try:
        if url.startswith("s3://"):
            parts = url.replace("s3://", "").split("/", 1)
            bucket, key = parts[0], parts[1]
            s3 = get_s3_client()
            response = s3.get_object(Bucket=bucket, Key=key)
            return None, None, response['Body'].read(), None
    except Exception as e:
        return None, None, None, None
    return None, None, None, None

def run_targeted_processing():
    if not os.path.exists(GROUND_TRUTH_CSV):
        print(f"❌ {GROUND_TRUTH_CSV} not found.")
        return

    print("🚀 Initializing Pipeline (Retry Mode)...")
    
    scout_layer = CloudStorageScout(s3_fetcher=custom_s3_fetcher)
    db_layer = MongoAdapter(os.getenv("MONGO_URI"), "hotel_invoice_db", "poc_prod_invoices")
    llm_layer = GeminiAdapter(os.getenv("GEMINI_API_KEY"))
    rag_layer = RAGRepairAgent("vector_store.faiss", "metadata.pkl", "all-MiniLM-L6-v2", os.getenv("GEMINI_API_KEY"))
    
    pipeline = Pipeline(db_layer, scout_layer, llm_layer, rag_layer)

    print(f"📂 Reading {GROUND_TRUTH_CSV}...")
    df = pd.read_csv(GROUND_TRUTH_CSV)
    
    # --- FILTERING LOGIC ---
    if TARGET_FILENAMES:
        print(f"🎯 Filtering for {len(TARGET_FILENAMES)} specific failure cases...")
        target_rows = df[df['filename'].isin(TARGET_FILENAMES)]
        if target_rows.empty:
            print("⚠️ Warning: None of the target filenames were found in the CSV!")
            return
    else:
        print("⚠️ No targets specified. Processing everything...")
        target_rows = df

    success_count = 0
    
    for _, row in tqdm(target_rows.iterrows(), total=len(target_rows)):
        filename = row['filename']
        raw_url = row['source_link']
        
        # S3 URI Conversion
        optimized_url = convert_to_s3_uri(raw_url)
        mongo_id = f"job_{filename}"
        
        # Check if already done (Skip unless forced)
        if not FORCE_RERUN:
            if db_layer.collection.find_one({"_id": mongo_id, "parser_status": "PARSED"}):
                 print(f"⏩ Skipping {filename}")
                 continue

        # Run Pipeline
        record = {"_id": mongo_id, "attachment_url": optimized_url}
        try:
            result = pipeline.run(record)
            if result: success_count += 1
        except Exception as e:
            print(f"❌ Error on {filename}: {e}")

    print("-" * 50)
    print(f"🏁 Retry Finished. Success: {success_count}/{len(target_rows)}")
    print("👉 Now run: python run_audit.py")

if __name__ == "__main__":
    run_targeted_processing()