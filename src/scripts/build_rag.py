import csv
import faiss
import pickle
import os
import sys
from sentence_transformers import SentenceTransformer

# --- CONFIGURATION ---
DATA_SOURCE = "invoices.csv"       # Pointing to your CSV file
OUTPUT_DIR = "rag_artifacts"       
MODEL_NAME = "all-MiniLM-L6-v2"

# ⚠️ EXACT MAPPING based on your CSV Headers
COLUMN_MAP = {
    "invoice_hotel_name": "invoice_hotel_name",  # Your header
    "hotel_address":      "hotel_address",       # Your header
    "hotel_gst_number":   "hotel_gst_number",    # Your header
    "state_code":         "state_code"           # Your header
}

if not os.path.exists(OUTPUT_DIR):
    os.makedirs(OUTPUT_DIR)

# Increase CSV field size limit for large descriptions
csv.field_size_limit(sys.maxsize)

def normalize_text(text):
    if not text: return ""
    return str(text).lower().strip()

def build_indices():
    print(f"⏳ Loading Embedding Model: {MODEL_NAME}...")
    model = SentenceTransformer(MODEL_NAME)
    
    names = []
    addresses = []
    metadata = []
    valid_count = 0
    
    print(f"📂 Reading Data from {DATA_SOURCE}...")
    
    try:
        # encoding='utf-8-sig' handles BOM if present (common in Excel CSVs)
        with open(DATA_SOURCE, mode='r', encoding='utf-8-sig', errors='replace') as csvfile:
            reader = csv.DictReader(csvfile)
            
            # Verify headers exist
            headers = reader.fieldnames
            print(f"   ℹ️  CSV Columns found: {headers}")
            
            # Validation Check
            missing_cols = []
            for internal_key, csv_header in COLUMN_MAP.items():
                if csv_header not in headers:
                    missing_cols.append(csv_header)
            
            if missing_cols:
                print(f"❌ CRITICAL ERROR: The following columns are missing in your CSV:")
                print(f"   {missing_cols}")
                print("   Please check spelling in COLUMN_MAP.")
                return

            for row in reader:
                # Extract fields using the map
                name = row.get(COLUMN_MAP["invoice_hotel_name"])
                addr = row.get(COLUMN_MAP["hotel_address"])
                gst  = row.get(COLUMN_MAP["hotel_gst_number"])
                state = row.get(COLUMN_MAP["state_code"])

                # Cleaning: Only index if we have a valid name
                if name and len(normalize_text(name)) > 2:
                    norm_name = normalize_text(name)
                    norm_addr = normalize_text(addr) if addr else "unknown address"
                    
                    names.append(norm_name)
                    addresses.append(norm_addr)
                    
                    # Store standardized metadata
                    metadata.append({
                        "invoice_hotel_name": name,
                        "hotel_address": addr,
                        "hotel_gst_number": gst,
                        "state_code": state
                    })
                    valid_count += 1
                    
    except FileNotFoundError:
        print(f"❌ Error: Could not find {DATA_SOURCE} in the current directory.")
        return
    except Exception as e:
        print(f"❌ Unexpected Error reading CSV: {e}")
        return

    if valid_count == 0:
        print("❌ Warning: No valid records found. Check your CSV data.")
        return

    print(f"🧩 Processing {valid_count} valid records...")

    # 2. CREATE EMBEDDINGS
    print("⚡ Encoding Names...")
    name_embeddings = model.encode(names, batch_size=64, show_progress_bar=True)
    
    print("⚡ Encoding Addresses...")
    addr_embeddings = model.encode(addresses, batch_size=64, show_progress_bar=True)

    # 3. BUILD FAISS INDICES
    d = name_embeddings.shape[1]
    
    print("🏗️ Building Name Index...")
    name_index = faiss.IndexFlatIP(d) 
    faiss.normalize_L2(name_embeddings)
    name_index.add(name_embeddings)
    
    print("🏗️ Building Address Index...")
    addr_index = faiss.IndexFlatIP(d)
    faiss.normalize_L2(addr_embeddings)
    addr_index.add(addr_embeddings)

    # 4. SAVE EVERYTHING
    print(f"💾 Saving Artifacts to {OUTPUT_DIR}/...")
    faiss.write_index(name_index, f"{OUTPUT_DIR}/name_vector_store.faiss")
    faiss.write_index(addr_index, f"{OUTPUT_DIR}/addr_vector_store.faiss")
    
    with open(f"{OUTPUT_DIR}/metadata.pkl", "wb") as f:
        pickle.dump(metadata, f)

    print("✅ Done! RAG Artifacts built successfully.")

if __name__ == "__main__":
    build_indices()