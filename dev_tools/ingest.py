import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
import faiss
import pickle
import logging
import re
import os
from sentence_transformers import SentenceTransformer

# Config
CSV_PATH = "invoices.csv" 
VECTOR_DB_PATH = "vector_store.faiss"
METADATA_PATH = "metadata.pkl"

logging.basicConfig(level=logging.INFO, format='%(message)s')

def normalize_text(text):
    if not isinstance(text, str): return ""
    text = text.lower()
    # Remove common invoice noise words to focus on Identity
    noise_words = [
        "gstin", "ph:", "phone", "email", "tel", "fax", "mob", "website", 
        "invoice", "bill to", "ship to", "supply", "place of", "state code"
    ]
    for word in noise_words:
        text = text.replace(word, "")
    
    # Keep only alphanumeric
    text = re.sub(r'[^a-z0-9\s]', ' ', text)
    return re.sub(r'\s+', ' ', text).strip()

def build():
    if not os.path.exists(CSV_PATH):
        print(f"❌ Error: '{CSV_PATH}' not found.")
        return

    print(f"📂 Loading {CSV_PATH}...")
    try:
        df = pd.read_csv(CSV_PATH)
        print(f"   - Loaded {len(df)} rows.")
    except Exception as e:
        print(f"❌ Error reading CSV: {e}")
        return

    # Fill NaNs
    df = df.fillna('')

    # --- ROBUST SIGNATURE CREATION ---
    # We repeat the Name 3x to give it higher 'Semantic Weight'
    # This prevents a long, wrong address from ruining the match.
    signatures = []
    for _, row in df.iterrows():
        name = normalize_text(row.get('invoice_hotel_name', ''))
        gst = normalize_text(row.get('hotel_gst_number', ''))
        addr = normalize_text(row.get('hotel_address', ''))
        
        # The Recipe: Name * 3 + GST + Address
        sig = f"{name} {name} {name} {gst} {addr}"
        signatures.append(sig)

    df['signature'] = signatures
    
    # Filter empty rows
    df = df[df['signature'].str.len() > 5]

    # Embed
    print("🧠 Generating embeddings (Semantic Weighting Applied)...")
    model = SentenceTransformer('all-MiniLM-L6-v2')
    embeddings = model.encode(df['signature'].tolist(), show_progress_bar=True)
    faiss.normalize_L2(embeddings)

    # Index
    print("🗂️  Indexing...")
    index = faiss.IndexFlatIP(embeddings.shape[1])
    index.add(embeddings)
    
    # Metadata
    metadata = df.to_dict('records')

    # Save
    print("💾 Saving artifacts...")
    faiss.write_index(index, VECTOR_DB_PATH)
    with open(METADATA_PATH, "wb") as f:
        pickle.dump(metadata, f)
    
    print(f"✅ Success! Created {VECTOR_DB_PATH} with {index.ntotal} vectors.")

if __name__ == "__main__":
    build()