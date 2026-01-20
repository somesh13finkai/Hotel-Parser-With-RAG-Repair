import pymongo
import os
import boto3
import certifi
from dotenv import load_dotenv

load_dotenv()

# --- CONFIGURATION ---
TARGET_FOLDER = "rag_repaired_evidence"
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

def run():
    # 1. Create Folder
    if not os.path.exists(TARGET_FOLDER):
        os.makedirs(TARGET_FOLDER)
        print(f"📁 Created folder: {TARGET_FOLDER}/")

    print("🔌 Connecting to DB...")
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client[DB_NAME][COLLECTION_NAME]
    s3 = get_s3_client()

    # 2. Query: Find ALL docs where rag_repair_log is NOT empty
    query = {"rag_repair_log": {"$ne": {}}}
    cursor = collection.find(query).sort("_id", -1) # Newest first
    
    files = list(cursor)
    print(f"🔍 Found {len(files)} files with RAG repairs.")
    print("-" * 60)

    log_entries = []

    # 3. Download Loop
    count = 0
    for doc in files:
        filename = doc["_id"].replace("job_", "")
        file_url = doc.get("source_file_link") or doc.get("attachment_url")
        repair_log = doc.get("rag_repair_log", {})

        # Build Log String
        log_str = f"📄 FILE: {filename}\n"
        for field, change in repair_log.items():
            log_str += f"   🔧 {field}: '{change.get('original_ocr')}' -> '{change.get('repaired_by_rag')}'\n"
        log_str += "-" * 50
        log_entries.append(log_str)

        print(f"⬇️  Downloading: {filename}")
        
        if file_url:
            local_path = os.path.join(TARGET_FOLDER, filename)
            if not os.path.exists(local_path):
                if download_file(s3, file_url, local_path):
                    count += 1
            else:
                print("    (Exists locally)")
        else:
            print("    ⚠️  No S3 URL found.")

    # 4. Save the Report
    with open(os.path.join(TARGET_FOLDER, "_repair_report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(log_entries))

    print("-" * 60)
    print(f"✅ Downloaded {count} new files to '{TARGET_FOLDER}/'")
    print(f"📝 detailed report saved to '{TARGET_FOLDER}/_repair_report.txt'")

if __name__ == "__main__":
    run()