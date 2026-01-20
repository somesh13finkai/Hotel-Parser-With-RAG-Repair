import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
import faiss
import pickle
import os
import logging
import json
from sentence_transformers import SentenceTransformer

# --- Configuration ---
VECTOR_DB_PATH = "vector_store.faiss"
METADATA_PATH = "metadata.pkl"
CSV_PATH = "invoices.csv"
MODEL_NAME = 'all-MiniLM-L6-v2'

# --- 1. DEFINE YOUR NEW DATA HERE ---
# You can add as many dictionaries as you want to this list.
NEW_RECORDS = [
    {
        'invoice_hotel_name': 'FORTUNE PLAZA HOTEL', 
        'hotel_gst_number': '29AAFFF8030Q1ZV', 
        'hotel_address': 'NH 66, Varamballi Village, Brahmavara, Udupi Karnataka 576213', 
        'state_code': '29'
    },
    # Copy-paste the block above to add more hotels...
]

logging.basicConfig(level=logging.INFO, format='%(message)s')
logger = logging.getLogger()

def add_records():
    if not NEW_RECORDS:
        logger.warning("⚠️ No new records defined in NEW_RECORDS list.")
        return

    # 1. Load Existing Resources
    logger.info("loading existing Vector DB and Metadata...")
    try:
        index = faiss.read_index(VECTOR_DB_PATH)
        with open(METADATA_PATH, "rb") as f:
            metadata = pickle.load(f)
    except Exception as e:
        logger.error(f"❌ Could not load existing DB. Run 'ingest.py' first! Error: {e}")
        return

    model = SentenceTransformer(MODEL_NAME)
    
    # 2. Prepare New Data
    new_vectors = []
    new_metadata = []
    
    print(f"Processing {len(NEW_RECORDS)} new records...")
    
    for record in NEW_RECORDS:
        # Create Signature (Must match ingest.py logic)
        name = record.get('invoice_hotel_name', '')
        gst = record.get('hotel_gst_number', '')
        addr = record.get('hotel_address', '')
        
        signature = f"{name} {gst} {addr}"
        
        # Standardize record for metadata (keys must match what ingest.py produces)
        meta_entry = {
            "hotel_name": name,
            "hotel_gst": gst,
            "hotel_address": addr,
            "state_code": record.get('state_code', ''),
            "signature": signature
        }
        
        new_metadata.append(meta_entry)
        new_vectors.append(signature)

    # 3. Create Embeddings
    logger.info("Generating embeddings...")
    embeddings = model.encode(new_vectors)
    faiss.normalize_L2(embeddings)

    # 4. Add to FAISS Index & Metadata List
    index.add(embeddings)
    metadata.extend(new_metadata)

    # 5. Save Back to Disk (The "Fast" Update)
    logger.info("💾 Saving updated Vector DB...")
    faiss.write_index(index, VECTOR_DB_PATH)
    with open(METADATA_PATH, "wb") as f:
        pickle.dump(metadata, f)

    # 6. Append to CSV (The "Persistent" Backup)
    # We format it exactly how your ingest.py expects (a stringified dict in 'parsed_json')
    logger.info("📝 Appending to invoices.csv for long-term storage...")
    
    csv_rows = []
    for record in NEW_RECORDS:
        # The CSV expects a column named 'parsed_json' with the dict inside as a string
        csv_rows.append({"parsed_json": str(record)})
    
    df_new = pd.DataFrame(csv_rows)
    
    # Append to CSV (create header only if file doesn't exist)
    header = not os.path.exists(CSV_PATH)
    df_new.to_csv(CSV_PATH, mode='a', header=header, index=False)

    logger.info(f"✅ Success! Added {len(NEW_RECORDS)} records.")
    logger.info(f"   - Total Vectors: {index.ntotal}")

if __name__ == "__main__":
    add_records()