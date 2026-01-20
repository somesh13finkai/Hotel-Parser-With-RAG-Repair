import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
import os
import re

# --- CONFIGURATION ---
INPUT_FILE = "invoices.csv"       # The file from your senior
OUTPUT_FILE = "ground_truth.csv"  # The file for run_audit.py

def clean_currency(val):
    """Converts '1,200.50' to float 1200.50"""
    try:
        if pd.isna(val) or val == "":
            return 0.0
        return float(str(val).replace(",", ""))
    except:
        return 0.0

def convert_date(val):
    """Converts YYYY-MM-DD to DD/MM/YYYY (or keeps as is if unsure)"""
    try:
        if pd.isna(val): return None
        # Assuming input is YYYY-MM-DD (e.g., 2025-11-05)
        # We want DD/MM/YYYY (e.g., 05/11/2025) to match common OCR output
        parts = str(val).split("-")
        if len(parts) == 3:
            return f"{parts[2]}/{parts[1]}/{parts[0]}"
        return val
    except:
        return val

def run_conversion():
    if not os.path.exists(INPUT_FILE):
        print(f"❌ Error: {INPUT_FILE} not found. Please put your senior's file in this folder.")
        return

    print(f"📂 Loading {INPUT_FILE}...")
    df_senior = pd.read_csv(INPUT_FILE)
    
    ground_truth_rows = []

    print(f"🔄 Converting {len(df_senior)} rows...")

    for _, row in df_senior.iterrows():
        # 1. Extract Filename from URL
        # URL: https://.../00010be4..._414265.pdf
        # We need: 00010be4..._414265.pdf
        url = str(row.get("attachment_url", ""))
        filename = url.split("/")[-1]
        
        # Skip if no valid filename
        if not filename or filename == "nan":
            continue

        # 2. Calculate Total Tax (Senior splits it, your pipeline sums it)
        cgst = clean_currency(row.get("total_cgst_amount"))
        sgst = clean_currency(row.get("total_sgst_amount"))
        igst = clean_currency(row.get("total_igst_amount"))
        tax_amt = cgst + sgst + igst

        # 3. Map Fields
        new_row = {
            "filename": filename,
            
            # Identity
            "invoice_hotel_name": row.get("vendor_master_hotel_name") if pd.notna(row.get("vendor_master_hotel_name")) else row.get("invoice_hotel_name"),
            "hotel_gst_number": row.get("hotel_gst_number"),
            "buyer_gst_number": row.get("client_gst_number"),
            "state_code": row.get("state_code"),

            # Numbers
            "invoice_number": row.get("invoice_number"),
            "invoice_date": convert_date(row.get("Formatted_invoice_date")),
            
            # Financials
            "total_amount": clean_currency(row.get("invoice_amount")),
            "subtotal_amount": clean_currency(row.get("subtotal_taxable_amount")),
            "tax_amount": tax_amt,
            "cgst_amount": cgst,
            "sgst_amount": sgst,
            "igst_amount": igst,
            
            # Helper for manual check
            "source_link": url 
        }
        
        ground_truth_rows.append(new_row)

    # Save
    df_out = pd.DataFrame(ground_truth_rows)
    df_out.to_csv(OUTPUT_FILE, index=False)
    
    print("-" * 50)
    print(f"✅ Success! Generated '{OUTPUT_FILE}' with {len(df_out)} records.")
    print("👉 Now run: python run_audit.py")

if __name__ == "__main__":
    run_conversion()