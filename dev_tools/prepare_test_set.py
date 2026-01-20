import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
import os

# --- CONFIG ---
INPUT_MASTER_FILE = "invoices.csv"  # Your Senior's file
OUTPUT_TEST_FILE = "testing.csv"    # The clean file for the AI
SAMPLE_SIZE = 5

def clean_float(val):
    try:
        return float(val) if pd.notna(val) else 0.0
    except:
        return 0.0

def prepare_data():
    if not os.path.exists(INPUT_MASTER_FILE):
        print(f"❌ Error: '{INPUT_MASTER_FILE}' not found.")
        return

    print(f"📂 Loading {INPUT_MASTER_FILE}...")
    df = pd.read_csv(INPUT_MASTER_FILE)
    
    # 1. Filter for VALID S3 Links only (Ignore broken Azure links)
    # We look for "s3" in the URL and ensure it's not empty
    df_clean = df[df['attachment_url'].str.contains("s3", na=False, case=False)].copy()
    
    print(f"   - Found {len(df_clean)} rows with S3 links.")
    
    # 2. Select top N
    df_batch = df_clean.head(SAMPLE_SIZE)
    
    # 3. Map Columns & Calculate Tax
    # We transform the Senior's format to match our Pipeline's Schema
    test_rows = []
    
    for _, row in df_batch.iterrows():
        url = row.get("attachment_url", "")
        filename = url.split("/")[-1]
        
        # Sum up taxes to get 'tax_amount'
        cgst = clean_float(row.get("total_cgst_amount"))
        sgst = clean_float(row.get("total_sgst_amount"))
        igst = clean_float(row.get("total_igst_amount"))
        total_tax = cgst + sgst + igst

        test_rows.append({
            "filename": filename,
            "source_link": url,
            
            # --- Identity ---
            # Prefer Master Name, fallback to extracted name
            "invoice_hotel_name": row.get("vendor_master_hotel_name") if pd.notna(row.get("vendor_master_hotel_name")) else row.get("invoice_hotel_name"),
            "hotel_gst_number": row.get("hotel_gst_number"),
            "buyer_gst_number": row.get("client_gst_number"),
            "state_code": row.get("state_code"),
            
            # --- Dates ---
            # Senior's file usually has YYYY-MM-DD
            "invoice_date": row.get("Formatted_invoice_date"), 
            
            # --- Financials ---
            "total_amount": clean_float(row.get("invoice_amount")),
            "subtotal_amount": clean_float(row.get("subtotal_taxable_amount")),
            "tax_amount": total_tax,
            "invoice_number": row.get("invoice_number")
        })

    # 4. Save
    df_final = pd.DataFrame(test_rows)
    df_final.to_csv(OUTPUT_TEST_FILE, index=False)
    
    print("-" * 40)
    print(f"✅ Success! Created '{OUTPUT_TEST_FILE}' with {len(df_final)} records.")
    print("👉 Next Step: Run 'python3 run_test_batch.py'")

if __name__ == "__main__":
    prepare_data()