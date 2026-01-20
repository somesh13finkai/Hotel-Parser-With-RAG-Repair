import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
import pymongo
import os
import certifi
from dotenv import load_dotenv
from tqdm import tqdm
import re
from dateutil import parser

# --- CONFIGURATION ---------------------------------------------------------
load_dotenv()

MONGO_URI = os.getenv("MONGO_URI")
DB_NAME = "hotel_invoice_db"
COLLECTION_NAME = "poc_prod_invoices"
TEST_CSV = "testing.csv"  # Ensure this matches your test file name
UNIQUE_ID_COLUMN = "filename"

# Fields to grade
FIELDS_TO_VALIDATE = [
    "invoice_hotel_name", 
    "hotel_gst_number", 
    "total_amount", 
    "subtotal_amount", 
    "tax_amount", 
    "invoice_date", 
    "invoice_number", 
    "buyer_gst_number", 
    "state_code"
]
# ---------------------------------------------------------------------------

def normalize_value(value, field_name):
    """
    Standardizes values to ensure fair comparison between CSV and AI output.
    """
    # 1. Handle Nulls/Empty
    if pd.isna(value) or value is None or str(value).strip() == "" or str(value).lower() == "nan":
        return None

    s_val = str(value).strip()

    # 2. Date Normalization (Parse to YYYY-MM-DD)
    if "date" in field_name:
        try:
            # This handles 05/04/2024, 2024-05-04, 05-Apr-2024 etc.
            dt = parser.parse(s_val, dayfirst=True)
            return dt.strftime("%Y-%m-%d")
        except:
            return s_val.lower()

    # 3. State Code Normalization (Handle 27.0 vs "27")
    if field_name == "state_code":
        try:
            # Convert float/string to integer string "27"
            return str(int(float(s_val)))
        except:
            return s_val

    # 4. Number Normalization (Remove currency symbols)
    if any(k in field_name for k in ["amount", "rate"]):
        try:
            # Remove non-numeric chars except dot
            clean_str = re.sub(r'[^\d.]', '', s_val)
            f_val = float(clean_str)
            if f_val == 0.0: return None # Treat 0.0 as missing data
            return round(f_val, 2)
        except:
            return None

    # 5. String Normalization (Lowercase, remove noise)
    s_val = s_val.lower()
    
    # Specific cleaning for GST/Invoice Numbers (remove special chars)
    if "gst_number" in field_name or "invoice_number" in field_name:
        s_val = re.sub(r'[^a-z0-9]', '', s_val) # Keep only alphanumeric
        s_val = s_val.replace('o', '0') # Fix common OCR typo

    return s_val

def grade():
    print("🚀 Grading Results (Smart Mode)...")
    
    # 1. Load Data
    try:
        df_truth = pd.read_csv(TEST_CSV)
        print(f"   - Loaded {len(df_truth)} rows from {TEST_CSV}")
    except FileNotFoundError:
        print(f"❌ Error: {TEST_CSV} not found.")
        return

    # 2. Connect to DB
    try:
        client = pymongo.MongoClient(MONGO_URI, tlsCAFile=certifi.where())
        collection = client[DB_NAME][COLLECTION_NAME]
    except Exception as e:
        print(f"❌ DB Error: {e}")
        return

    stats = {field: {"correct": 0, "total": 0} for field in FIELDS_TO_VALIDATE}
    errors = []

    print("   - Comparing...")

    # 3. Iterate & Grade
    for _, row in tqdm(df_truth.iterrows(), total=len(df_truth)):
        # Construct ID (e.g., job_invoice.pdf)
        filename = row.get(UNIQUE_ID_COLUMN)
        if not filename: continue
        
        mongo_id = f"job_{filename}"
        doc = collection.find_one({"_id": mongo_id})
        
        if not doc:
            # Skip if AI hasn't processed this file yet
            continue
        
        ai_data = doc.get("final_repaired_data", {})

        for field in FIELDS_TO_VALIDATE:
            truth_raw = row.get(field)
            ai_raw = ai_data.get(field)

            # Normalize both sides
            truth = normalize_value(truth_raw, field)
            ai = normalize_value(ai_raw, field)

            # SKIP if Ground Truth is missing (Don't penalize AI)
            if truth is None: 
                continue

            stats[field]["total"] += 1
            is_match = False

            # --- SMART MATCHING LOGIC ---
            
            # A. Number Tolerance (0.05)
            if any(k in field for k in ["amount", "rate"]) and isinstance(truth, float) and isinstance(ai, float):
                if abs(truth - ai) <= 0.05:
                    is_match = True
            
            # B. State Code Integer Compare
            elif field == "state_code" and truth and ai:
                if truth == ai:
                    is_match = True
            
            # C. Standard Exact Match
            elif truth == ai:
                is_match = True

            # --- RECORD RESULT ---
            if is_match:
                stats[field]["correct"] += 1
            else:
                errors.append({
                    "file": filename,
                    "field": field,
                    "truth": truth,
                    "ai": ai
                })

    # 4. Generate Report
    print("\n" + "="*40)
    print(f"{'📊 FINAL ACCURACY REPORT':^40}")
    print("="*40)
    
    total_correct = sum(s["correct"] for s in stats.values())
    total_checks = sum(s["total"] for s in stats.values())
    
    for f in FIELDS_TO_VALIDATE:
        s = stats[f]
        if s["total"] > 0:
            pct = (s["correct"] / s["total"]) * 100
            print(f"- {f:<20}: {pct:6.2f}% ({s['correct']}/{s['total']})")
    
    print("-" * 40)
    if total_checks > 0:
        overall_acc = (total_correct / total_checks) * 100
        print(f"  OVERALL ACCURACY    : {overall_acc:6.2f}%")
    else:
        print("  OVERALL ACCURACY    : N/A (No data checked)")
    print("-" * 40)

    if errors:
        print("\n--- ❌ TOP 10 ERRORS ---")
        for i, e in enumerate(errors[:10]):
            print(f"{i+1}. [{e['field']}]")
            print(f"   File : {e['file']}")
            print(f"   Truth: {e['truth']}")
            print(f"   AI   : {e['ai']}")
            print("-" * 20)

if __name__ == "__main__":
    grade()