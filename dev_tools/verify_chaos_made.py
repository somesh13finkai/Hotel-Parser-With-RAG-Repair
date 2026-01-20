import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import os
import json
from dotenv import load_dotenv
from src.adapters import RAGRepairAgent

load_dotenv()

def run_chaos_test():
    print("🧪 Starting CHAOS TEST (Simulating Bad OCR)...")
    
    # 1. Initialize RAG Agent
    rag = RAGRepairAgent(
        "vector_store.faiss", "metadata.pkl", "all-MiniLM-L6-v2", 
        os.getenv("GEMINI_API_KEY"), 
        ["invoice_hotel_name", "hotel_gst_number", "hotel_address", "state_code"]
    )

    # 2. Create a "Broken" Invoice (Simulating terrible OCR)
    # Real Hotel: ASHTVINAYAK LEISURE (GST ending in M1ZD)
    # We will corrupt the Name, the GST, and the Address.
    bad_ocr_input = {
        "invoice_hotel_name": "Ash Vinayak Lezure Pvt Ltd",  # BAD SPELLING
        "hotel_gst_number": "23AAICA5367MIZD",             # TYPO ('I' instead of '1')
        "hotel_address": "Some random place in Indore",      # BAD ADDRESS
        "state_code": "23",
        "buyer_gst_number": "23AAHCC1775A1Z5",               # This is Cleartrip (Aggregator)
        "total_amount": 13440.0                              # Financials (Should NOT be touched)
    }

    print("\n❌ INPUT (Bad OCR):")
    print(json.dumps(bad_ocr_input, indent=2))

    # 3. Run Repair
    print("\n⚙️  Running RAG Repair...")
    repaired_output = rag.repair(bad_ocr_input)

    # 4. Show Result
    print("\n✅ OUTPUT (Repaired):")
    print(json.dumps(repaired_output, indent=2))

    # 5. Validation
    if repaired_output["hotel_gst_number"] == "23AAICA5367M1ZD":
        print("\n🏆 SUCCESS: GST Typo Fixed!")
    else:
        print("\n💀 FAILURE: GST Typo remained.")

    if "ASHTVINAYAK" in repaired_output["invoice_hotel_name"].upper():
        print("🏆 SUCCESS: Name Normalized!")
    else:
        print("💀 FAILURE: Name remained bad.")

if __name__ == "__main__":
    run_chaos_test()