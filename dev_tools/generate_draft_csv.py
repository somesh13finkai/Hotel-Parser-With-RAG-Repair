import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pymongo
import pandas as pd
import os
import certifi
import boto3
from dotenv import load_dotenv
from tqdm import tqdm

load_dotenv()

# --- CONFIGURATION ---
MONGO_URI = os.getenv("MONGO_URI")
DB_NAME = "hotel_invoice_db"
COLLECTION_NAME = "poc_prod_invoices"
OUTPUT_CSV = "ground_truth_DRAFT.csv"
DOWNLOAD_FOLDER = "ground_truth_documents"
SAMPLE_SIZE = 20  # Number of files to verify

def fetch_and_generate():
    # 1. Setup S3 Client
    s3_client = boto3.client(
        's3',
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY")
    )

    # 2. Setup MongoDB Connection (Secure)
    client = pymongo.MongoClient(MONGO_URI, tlsCAFile=certifi.where())
    collection = client[DB_NAME][COLLECTION_NAME]

    # 3. Create Local Folder
    if not os.path.exists(DOWNLOAD_FOLDER):
        os.makedirs(DOWNLOAD_FOLDER)
        print(f"📁 Created folder: {DOWNLOAD_FOLDER}/")

    # 4. Fetch Records
    cursor = collection.find(
        {"parser_status": "PARSED"}
    ).sort("_id", -1).limit(SAMPLE_SIZE)

    rows = []
    print(f"📥 Fetching last {SAMPLE_SIZE} records...")

    for doc in tqdm(list(cursor), desc="Downloading Files"):
        data = doc.get("final_repaired_data", {})
        
        # ID and Filename
        mongo_id = doc.get("_id", "")
        filename = mongo_id.replace("job_", "")
        
        # S3 Link Parsing
        s3_url = doc.get("source_file_link", "")
        local_file_path = "File Not Found"

        if s3_url.startswith("s3://"):
            try:
                # Parse s3://bucket/key
                parts = s3_url.replace("s3://", "").split("/", 1)
                bucket, key = parts[0], parts[1]
                
                # Define local path
                local_path = os.path.join(DOWNLOAD_FOLDER, filename)
                
                # Download
                s3_client.download_file(bucket, key, local_path)
                local_file_path = local_path
            except Exception as e:
                print(f"❌ Failed to download {filename}: {e}")

        # Build CSV Row
        row = {
            "filename": filename,
            "local_file_path": local_file_path,  # <--- Points to the folder now
            
            # Fields to Verify
            "invoice_hotel_name": data.get("invoice_hotel_name", ""),
            "hotel_gst_number": data.get("hotel_gst_number", ""),
            "invoice_number": data.get("invoice_number", ""),
            "invoice_date": data.get("invoice_date", ""),
            "total_amount": data.get("total_amount", 0),
            "tax_amount": data.get("tax_amount", 0),
            "subtotal_amount": data.get("subtotal_amount", 0),
            "cgst_amount": data.get("cgst_amount", 0),
            "sgst_amount": data.get("sgst_amount", 0),
            "buyer_gst_number": data.get("buyer_gst_number", ""),
            "state_code": data.get("state_code", "")
        }
        rows.append(row)

    if not rows:
        print("❌ No parsed records found.")
        return

    # 5. Save CSV
    df = pd.DataFrame(rows)
    df.to_csv(OUTPUT_CSV, index=False)
    print(f"\n✅ Success! Documents downloaded to: {DOWNLOAD_FOLDER}/")
    print(f"✅ Draft CSV saved to: {OUTPUT_CSV}")

if __name__ == "__main__":
    fetch_and_generate()