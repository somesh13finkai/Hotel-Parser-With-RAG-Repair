import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
import pymongo
import os
import certifi
from dotenv import load_dotenv

load_dotenv()

# --- CONFIG ---
MONGO_URI = os.getenv("MONGO_URI")
DB_NAME = "hotel_invoice_db"
COLLECTION_NAME = "poc_prod_invoices"
BIG_FILE = "ground_truth.csv"       # The 57k record file
LITE_FILE = "ground_truth_lite.csv" # The output file (small)

def filter_csv():
    # 1. Connect to DB
    print("🔌 Connecting to MongoDB...")
    client = pymongo.MongoClient(MONGO_URI, tlsCAFile=certifi.where())
    collection = client[DB_NAME][COLLECTION_NAME]

    # 2. Get all Processed IDs
    # We only want files where parser_status is "PARSED"
    print("🔍 Fetching list of processed files from DB...")
    cursor = collection.find({"parser_status": "PARSED"}, {"_id": 1})
    
    # Extract clean filenames (remove "job_" prefix)
    processed_filenames = set()
    for doc in cursor:
        clean_name = doc["_id"].replace("job_", "")
        processed_filenames.add(clean_name)
    
    print(f"   - Found {len(processed_filenames)} processed invoices in DB.")

    # 3. Load the Big CSV
    if not os.path.exists(BIG_FILE):
        print(f"❌ Error: {BIG_FILE} not found.")
        return

    print(f"📂 Loading {BIG_FILE} (57k records)...")
    df = pd.read_csv(BIG_FILE)

    # 4. Filter
    # Keep row ONLY if 'filename' is in our processed_filenames set
    df_lite = df[df['filename'].isin(processed_filenames)]
    
    print(f"📉 Filtering down...")
    print(f"   - Original Rows: {len(df)}")
    print(f"   - Matching Rows: {len(df_lite)}")

    # 5. Save
    df_lite.to_csv(LITE_FILE, index=False)
    print(f"✅ Created '{LITE_FILE}'")
    print("👉 Now run audit on this file:\n   python run_audit.py")

if __name__ == "__main__":
    filter_csv()