import os
import csv
import pymongo
import certifi
from dotenv import load_dotenv
from rapidfuzz import fuzz 
import urllib.parse

load_dotenv()

CSV_PATH = "invoices.csv"
DB_NAME = "hotel_invoice_db"
COLLECTION_NAME = "poc_prod_invoices"

FIELD_MAP = {
    "hotel_gst_number": "hotel_gst_number", 
    "invoice_number":   "invoice_number",
    "invoice_date":     "invoice_date",
    "invoice_amount":   "total_amount"
}

def normalize(val):
    if not val: return ""
    return str(val).lower().strip().replace(" ", "").replace("-", "").replace("/", "")

def get_clean_filename(url):
    """Robust filename extractor"""
    if not url: return ""
    # Decode URL (handle %20, etc)
    url = urllib.parse.unquote(url)
    # Get last part
    fname = url.split("/")[-1]
    # Remove query params (?sig=...)
    fname = fname.split("?")[0]
    return fname.strip()

def to_float(val):
    try:
        if not val: return 0.0
        return float(str(val).replace(",", "").strip())
    except:
        return 0.0

def check_accuracy():
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client[DB_NAME][COLLECTION_NAME]
    
    print("📂 Loading Ground Truth from CSV...")
    truth_map = {}
    
    # Debug: Print first 3 CSV filenames
    debug_csv_names = []

    try:
        with open(CSV_PATH, 'r', encoding='utf-8-sig', errors='replace') as f:
            reader = csv.DictReader(f)
            for row in reader:
                url = row.get("attachment_url", "")
                if url:
                    fname = get_clean_filename(url)
                    truth_map[fname] = row
                    if len(debug_csv_names) < 3: debug_csv_names.append(fname)
    except Exception as e:
        print(f"❌ Error reading CSV: {e}")
        return

    print(f"✅ Loaded {len(truth_map)} reference records.")
    print(f"ℹ️  Example CSV Filenames: {debug_csv_names}")

    print("🔍 Comparing AI Output vs. CSV Truth...")
    results = collection.find({"parser_status": "PARSED"})
    
    stats = {field: {"correct": 0, "total": 0} for field in FIELD_MAP.keys()}
    stats["total_tax_amount"] = {"correct": 0, "total": 0}
    
    mismatches = []
    processed_count = 0
    missing_in_csv = 0

    # Debug: Print first 3 DB filenames
    debug_db_names = []

    for doc in results:
        url = doc.get("source_file_link") or doc.get("file_url")
        fname = get_clean_filename(url)
        
        if len(debug_db_names) < 3: debug_db_names.append(fname)
        
        if not fname or fname not in truth_map:
            missing_in_csv += 1
            continue
            
        processed_count += 1
        truth = truth_map[fname]
        ai_data = doc.get("final_repaired_data", {})
        
        # A. Check Standard Fields
        for csv_header, json_key in FIELD_MAP.items():
            val_truth = normalize(truth.get(csv_header, ""))
            val_ai = normalize(ai_data.get(json_key, ""))
            
            if "amount" in json_key:
                match = abs(to_float(truth.get(csv_header)) - to_float(ai_data.get(json_key))) < 1.0
            else:
                match = (val_truth == val_ai)
                if not match and "invoice_number" in json_key and val_truth and val_ai:
                    if fuzz.ratio(val_truth, val_ai) > 90: match = True

            stats[csv_header]["total"] += 1
            if match:
                stats[csv_header]["correct"] += 1
            else:
                mismatches.append({
                    "file": fname, "field": csv_header,
                    "csv": truth.get(csv_header), "ai": ai_data.get(json_key)
                })

        # B. Check Tax
        csv_tax = to_float(truth.get("total_cgst_amount")) + \
                  to_float(truth.get("total_sgst_amount")) + \
                  to_float(truth.get("total_igst_amount"))
        ai_tax = to_float(ai_data.get("tax_amount"))
        
        if abs(csv_tax - ai_tax) < 1.0:
            stats["total_tax_amount"]["correct"] += 1
        else:
             mismatches.append({
                "file": fname, "field": "total_tax_amount",
                "csv": csv_tax, "ai": ai_tax
            })
        stats["total_tax_amount"]["total"] += 1

    print(f"ℹ️  Example DB Filenames:  {debug_db_names}")
    print(f"⚠️  Files found in DB but NOT in CSV: {missing_in_csv}")

    print("\n" + "="*50)
    print(f"📊 RECONCILIATION ACCURACY REPORT (Samples: {processed_count})")
    print("="*50)
    print(f"{'FIELD':<20} | {'ACCURACY':<10} | {'ERRORS':<10}")
    print("-" * 50)
    
    for field, data in stats.items():
        if data["total"] > 0:
            acc = (data["correct"] / data["total"]) * 100
            print(f"{field:<20} | {acc:.1f}%      | {data['total'] - data['correct']}")
        else:
            print(f"{field:<20} | N/A        | 0")

    if mismatches:
        print("\n❌ TOP MISMATCHES (First 5):")
        for m in mismatches[:5]:
            print(f"[{m['field']}] {m['file']}")
            print(f"   CSV: {m['csv']}")
            print(f"   AI : {m['ai']}")
            print("-" * 30)

if __name__ == "__main__":
    check_accuracy()