import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import pandas as pd
import re
from collections import Counter

# CONFIG
INPUT_FILE = "invoices.csv"
OUTPUT_FILE = "golden_master_vendors.csv"

def clean_text(text):
    if pd.isna(text): return ""
    return str(text).strip().replace('\n', ' ').replace('\r', '')

def get_best_value(series, strategy="mode"):
    """
    Finds the best value from a list of potential values (e.g., list of names for one GST).
    """
    # Filter out garbage
    valid_values = [str(x).strip() for x in series if pd.notna(x) and len(str(x)) > 3]
    
    if not valid_values:
        return None

    if strategy == "mode":
        # Return most frequent value
        counts = Counter(valid_values)
        return counts.most_common(1)[0][0]
    
    if strategy == "longest":
        # Return the longest string (good for addresses)
        return max(valid_values, key=len)

    return valid_values[0]

def run_distillation():
    print(f"🚀 Loading {INPUT_FILE} (This might take a moment)...")
    
    # Read only identifying columns to save memory
    cols_to_use = [
        'hotel_gst_number', 
        'vendor_master_hotel_name', 
        'invoice_hotel_name', 
        'hotel_address', 
        'state_code'
    ]
    
    try:
        # Check if columns exist first
        df_preview = pd.read_csv(INPUT_FILE, nrows=1)
        available_cols = [c for c in cols_to_use if c in df_preview.columns]
        
        df = pd.read_csv(INPUT_FILE, usecols=available_cols, dtype=str)
    except Exception as e:
        print(f"❌ Error: {e}")
        return

    print(f"   - Raw Rows: {len(df)}")

    # 1. Clean GSTs
    # Remove rows with no GST or invalid length
    df['hotel_gst_number'] = df['hotel_gst_number'].apply(lambda x: str(x).upper().replace(' ', '').strip())
    df = df[df['hotel_gst_number'].str.len() == 15]
    
    print(f"   - Rows with Valid GSTs: {len(df)}")

    # 2. Group by GST (The Distillation)
    print("⚗️  Distilling Golden Records...")
    
    golden_records = []
    
    # Group object
    grouped = df.groupby('hotel_gst_number')

    for gst, group in grouped:
        # A. Determine Best Name
        # Priority 1: Most common 'vendor_master_hotel_name'
        best_name = get_best_value(group.get('vendor_master_hotel_name', pd.Series()), strategy="mode")
        
        # Priority 2: If no vendor master, use most common extracted name
        if not best_name:
            best_name = get_best_value(group.get('invoice_hotel_name', pd.Series()), strategy="mode")
            
        # B. Determine Best Address (Longest is usually best)
        best_addr = get_best_value(group.get('hotel_address', pd.Series()), strategy="longest")
        
        # C. Determine State Code (Most frequent)
        best_state = get_best_value(group.get('state_code', pd.Series()), strategy="mode")

        if best_name:
            golden_records.append({
                "hotel_gst_number": gst,
                "invoice_hotel_name": clean_text(best_name), # We map this to 'invoice_hotel_name' for the pipeline
                "hotel_address": clean_text(best_addr),
                "state_code": best_state
            })

    # 3. Save
    golden_df = pd.DataFrame(golden_records)
    
    # Additional cleanup on final DF
    golden_df = golden_df.drop_duplicates(subset=['hotel_gst_number'])
    
    print(f"💾 Saving {len(golden_df)} unique Golden Records to {OUTPUT_FILE}...")
    golden_df.to_csv(OUTPUT_FILE, index=False)
    
    print("-" * 40)
    print("✅ DONE! You have compressed your dirty history into a clean Master File.")
    print("👉 Next Steps:")
    print(f"   1. Rename '{OUTPUT_FILE}' to 'invoices.csv'")
    print(f"   2. Run 'python3 ingest.py'")

if __name__ == "__main__":
    run_distillation()