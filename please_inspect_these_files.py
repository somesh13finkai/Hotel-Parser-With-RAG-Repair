import pymongo
import os
import boto3
import certifi
from dotenv import load_dotenv

load_dotenv()

# --- CONFIGURATION ---
TARGET_FOLDER = "please_check_these_files"
DB_NAME = "hotel_invoice_db"
COLLECTION_NAME = "poc_prod_invoices"

def get_s3_client():
    return boto3.client(
        's3',
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY")
    )

def run():
    # 1. Create Folder
    if not os.path.exists(TARGET_FOLDER):
        os.makedirs(TARGET_FOLDER)
        print(f"📁 Created folder: {TARGET_FOLDER}/")

    print("🔌 Connecting to DB...")
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client[DB_NAME][COLLECTION_NAME]
    s3 = get_s3_client()

    # 2. Query: Get the exact same files shown in your log
    # (Files with repairs, sorted by newest first, limit 5)
    query = {"rag_repair_log": {"$ne": {}}}
    cursor = collection.find(query).sort("_id", -1).limit(5)
    
    files_found = list(cursor)
    print(f"🔍 Found {len(files_found)} repaired files.")

    # 3. Download Loop
    for doc in files_found:
        filename = doc["_id"].replace("job_", "")
        file_url = doc.get("source_file_link") or doc.get("attachment_url")
        
        print(f"⬇️  Downloading: {filename}")

        if file_url and file_url.startswith("s3://"):
            local_path = os.path.join(TARGET_FOLDER, filename)
            
            # Parse S3 URL
            parts = file_url.replace("s3://", "").split("/", 1)
            bucket, key = parts[0], parts[1]
            
            try:
                s3.download_file(bucket, key, local_path)
                print("   ✅ Success")
            except Exception as e:
                print(f"   ❌ Failed: {e}")
        else:
            print(f"   ⚠️  Invalid or missing S3 URL: {file_url}")

    print(f"\n📂 Check folder: '{TARGET_FOLDER}/'")

if __name__ == "__main__":
    run()