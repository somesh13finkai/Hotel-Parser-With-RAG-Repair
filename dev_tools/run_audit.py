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

# --- CONFIGURATION ---
load_dotenv()
MONGO_URI = os.getenv("MONGO_URI")
DB_NAME = "hotel_invoice_db"
COLLECTION_NAME = "poc_prod_invoices"
GROUND_TRUTH_CSV_PATH = "ground_truth_lite.csv"
UNIQUE_ID_COLUMN = "filename"

FIELDS_TO_VALIDATE = [
    "invoice_hotel_name", "hotel_gst_number", "total_amount", 
    "subtotal_amount", "tax_amount", "invoice_date", 
    "invoice_number", "buyer_gst_number", "state_code"
]

def normalize_date(date_str):
    """ Tries to parse date into YYYY-MM-DD format """
    if not date_str or pd.isna(date_str): return None
    try:
        dt = parser.parse(str(date_str))
        return dt.strftime("%Y-%m-%d")
    except:
        return str(date_str).strip()

def normalize_value(value, field_name):
    if pd.isna(value) or value is None or str(value).strip() == "":
        return None

    s_val = str(value).strip()

    # 1. State Code: Handle 27.0 vs 27
    if field_name == "state_code":
        try:
            return str(int(float(s_val)))
        except:
            return s_val

    # 2. Date Normalization
    if "date" in field_name:
        return normalize_date(s_val)

    # 3. Currency: Handle 0.0 vs 0
    if any(k in field_name for k in ["amount", "rate"]):
        try:
            f_val = float(re.sub(r'[^\d.]', '', s_val))
            if f_val == 0.0: return None # Treat 0.0 as "Unknown/Missing"
            return round(f_val, 2)
        except:
            return None

    # 4. Strings: Lowercase & Strip
    s_val = s_val.lower()
    if "gst_number" in field_name:
        s_val = re.sub(r'[^a-z0-9]', '', s_val).replace('o', '0')

    return s_val

def run_accuracy_test():
    print("🚀 Starting Smart Audit...")

    try:
        df_truth = pd.read_csv(GROUND_TRUTH_CSV_PATH)
    except FileNotFoundError:
        print("❌ CSV not found.")
        return

    try:
        client = pymongo.MongoClient(MONGO_URI, tlsCAFile=certifi.where())
        collection = client[DB_NAME][COLLECTION_NAME]
    except Exception as e:
        print(f"❌ DB Error: {e}")
        return

    accuracy_stats = {field: {"correct": 0, "total": 0} for field in FIELDS_TO_VALIDATE}
    discrepancies = []
    
    print("\n🔬 Comparing...")
    
    for _, truth_row in tqdm(df_truth.iterrows(), total=len(df_truth)):
        unique_id = truth_row[UNIQUE_ID_COLUMN]
        mongo_id = f"job_{unique_id}"
        predicted_record = collection.find_one({"_id": mongo_id})

        if not predicted_record: continue
            
        predicted_data = predicted_record.get("final_repaired_data", {})

        for field in FIELDS_TO_VALIDATE:
            truth_raw = truth_row.get(field)
            ai_raw = predicted_data.get(field)

            truth_val = normalize_value(truth_raw, field)
            ai_val = normalize_value(ai_raw, field)

            # SKIP if Ground Truth is missing (Don't punish AI for Senior's missing data)
            if truth_val is None:
                continue

            accuracy_stats[field]["total"] += 1

            if truth_val == ai_val:
                accuracy_stats[field]["correct"] += 1
            else:
                discrepancies.append({
                    "file": unique_id,
                    "field": field,
                    "truth": truth_val,
                    "ai": ai_val
                })

    print("\n\n--- 📊 SMART ACCURACY REPORT ---")
    total_correct = 0
    total_comparisons = 0

    for field, stats in accuracy_stats.items():
        if stats["total"] > 0:
            acc = (stats["correct"] / stats["total"]) * 100
            print(f"- {field:<20}: {acc:6.2f}%  ({stats['correct']}/{stats['total']})")
            total_correct += stats["correct"]
            total_comparisons += stats["total"]
    
    if total_comparisons > 0:
        overall_accuracy = (total_correct / total_comparisons) * 100
        print("-" * 28)
        print(f"  {'OVERALL ACCURACY':<20}: {overall_accuracy:6.2f}%")
        print("-" * 28)

    if discrepancies:
        print("\n--- ❌ REAL ERRORS (First 10) ---")
        for d in discrepancies[:10]:
            print(f"[{d['field']}] Truth: {d['truth']} | AI: {d['ai']}  ({d['file']})")

if __name__ == "__main__":
    run_accuracy_test()