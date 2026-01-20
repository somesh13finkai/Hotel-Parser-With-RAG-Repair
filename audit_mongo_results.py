import os
import json
import boto3
import pymongo
import certifi
import time
import logging
import pandas as pd
from tqdm import tqdm
from dotenv import load_dotenv
from rapidfuzz import fuzz
from google import genai
from google.genai import types

# --- CONFIGURATION ---
load_dotenv()

# Limit how many recent MongoDB records to audit
AUDIT_SAMPLE_SIZE = 40 

# The Judge Model
JUDGE_MODEL_ID = "gemini-3-pro-preview"
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

# DB Config
MONGO_URI = os.getenv("MONGO_URI")
DB_NAME = "hotel_invoice_db"
COLLECTION_NAME = "poc_prod_invoices"

# Setup Logging
logging.basicConfig(level=logging.ERROR)

# --- CONNECT TO INFRASTRUCTURE ---
try:
    mongo_client = pymongo.MongoClient(MONGO_URI, tlsCAFile=certifi.where())
    collection = mongo_client[DB_NAME][COLLECTION_NAME]
    
    s3_client = boto3.client(
        's3',
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID"),
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY")
    )
    
    genai_client = genai.Client(api_key=GEMINI_API_KEY)
except Exception as e:
    print(f"❌ Connection Error: {e}")
    exit()

# --- HELPER FUNCTIONS ---
def get_file_bytes_from_s3(s3_url):
    """Parses s3://bucket/key and downloads bytes"""
    try:
        if not s3_url: return None
        
        if s3_url.startswith("s3://"):
            parts = s3_url.replace("s3://", "").split("/", 1)
            bucket, key = parts[0], parts[1]
            response = s3_client.get_object(Bucket=bucket, Key=key)
            return response['Body'].read()
        elif s3_url.startswith("http"):
            # Fallback for http links if configured differently
            import requests
            return requests.get(s3_url).content
    except Exception as e:
        # logging.error(f"S3 Download Failed: {e}")
        return None
    return None

def clean_gst(val):
    if not val: return "MISSING"
    return str(val).upper().replace(" ", "").replace("-", "").strip()

def clean_amt(val):
    try:
        return float(str(val).replace(",", "").replace("₹", "").strip())
    except:
        return 0.0

def get_judge_verdict(file_bytes, filename):
    """Asks Gemini 3 Pro to extract Ground Truth"""
    try:
        prompt = """
        You are a Forensic Auditor. Review this invoice.
        Extract the exact values found on the document.
        Return JSON ONLY.

        Fields:
        - invoice_hotel_name (String)
        - hotel_gst_number (String)
        - total_amount (Float)
        - tax_amount (Float)
        - invoice_date (YYYY-MM-DD)
        - buyer_gst_number (String)
        - state_code (String)
        """
        
        doc_part = types.Part.from_bytes(
            data=file_bytes, 
            mime_type="application/pdf"
        )
        
        response = genai_client.models.generate_content(
            model=JUDGE_MODEL_ID,
            contents=[prompt, doc_part],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0
            )
        )
        
        parsed = json.loads(response.text)
        
        # --- FIX: Handle List vs Dict ---
        if isinstance(parsed, list):
            if len(parsed) > 0:
                return parsed[0] # Unwrap the first item
            else:
                return {} # Empty list
                
        return parsed

    except Exception as e:
        print(f"   ⚠️ Judge failed on {filename}: {e}")
        return None

# --- MAIN AUDIT LOGIC ---
def run_audit():
    print(f"🕵️  Connecting to MongoDB: {DB_NAME}.{COLLECTION_NAME}...")
    
    # 1. Fetch Recent Processed Records
    cursor = collection.find({"parser_status": "PARSED"}).sort("_id", -1).limit(AUDIT_SAMPLE_SIZE)
    records = list(cursor)
    
    if not records:
        print("❌ No 'PARSED' records found in MongoDB. Run main.py first.")
        return

    print(f"📋 Auditing last {len(records)} records against {JUDGE_MODEL_ID}...")

    results = []
    
    # 2. Iterate and Judge
    for doc in tqdm(records):
        mongo_id = doc.get("_id")
        
        # Handle different URL keys depending on your DB version
        s3_url = doc.get("source_file_link") or doc.get("file_url") or doc.get("attachment_url")
        
        system_data = doc.get("final_repaired_data", {}) # The final output of your pipeline
        
        if not s3_url:
            continue

        # A. Download File
        file_bytes = get_file_bytes_from_s3(s3_url)
        if not file_bytes:
            print(f"   ⚠️ Could not download: {mongo_id}")
            continue

        # B. Get Judge's Opinion
        judge_data = get_judge_verdict(file_bytes, mongo_id)
        
        # Check if judge_data is valid before proceeding
        if not judge_data or not isinstance(judge_data, dict):
            # print(f"   ⚠️ Invalid Judge Data for {mongo_id}")
            continue

        # C. Compare (The Trial)
        row = {"mongo_id": mongo_id}
        
        # --- GST CHECK ---
        sys_gst = clean_gst(system_data.get("hotel_gst_number"))
        jud_gst = clean_gst(judge_data.get("hotel_gst_number"))
        row["gst_match"] = (sys_gst == jud_gst)
        row["sys_gst"] = sys_gst
        row["jud_gst"] = jud_gst

        # --- AMOUNT CHECK ---
        sys_amt = clean_amt(system_data.get("total_amount"))
        jud_amt = clean_amt(judge_data.get("total_amount"))
        # Allow small floating point diff
        row["amt_match"] = abs(sys_amt - jud_amt) < 1.0
        row["sys_amt"] = sys_amt
        row["jud_amt"] = jud_amt

        # --- NAME CHECK ---
        sys_name = str(system_data.get("invoice_hotel_name", "")).strip().lower()
        jud_name = str(judge_data.get("invoice_hotel_name", "")).strip().lower()
        score = fuzz.ratio(sys_name, jud_name)
        row["name_match"] = score > 85
        row["sys_name"] = sys_name
        row["jud_name"] = jud_name
        
        results.append(row)

    # --- REPORTING ---
    if not results:
        print("❌ No valid comparisons made.")
        return

    df = pd.DataFrame(results)
    
    print("\n" + "="*50)
    print("📢 PRODUCTION AUDIT REPORT")
    print("="*50)
    print(f"Sample Size: {len(df)}")
    
    gst_acc = (df['gst_match'].sum() / len(df)) * 100
    amt_acc = (df['amt_match'].sum() / len(df)) * 100
    name_acc = (df['name_match'].sum() / len(df)) * 100
    
    print(f"✅ GST Accuracy      : {gst_acc:.2f}%")
    print(f"✅ Amount Accuracy   : {amt_acc:.2f}%")
    print(f"✅ Name Accuracy     : {name_acc:.2f}%")
    print("-" * 50)
    
    # Show Failures
    failures = df[(~df['gst_match']) | (~df['amt_match'])]
    if not failures.empty:
        print("\n❌ CRITICAL DISCREPANCIES (System vs Judge):")
        for _, fail in failures.iterrows():
            print(f"\n📄 ID: {fail['mongo_id']}")
            if not fail['gst_match']:
                print(f"   - GST Diff: Sys[{fail['sys_gst']}] != Judge[{fail['jud_gst']}]")
            if not fail['amt_match']:
                print(f"   - Amt Diff: Sys[{fail['sys_amt']}] != Judge[{fail['jud_amt']}]")
    
    # Save to CSV
    df.to_csv("audit_report.csv", index=False)
    print("\n📄 Detailed report saved to 'audit_report.csv'")

if __name__ == "__main__":
    run_audit()