import pymongo
import os
import certifi
from dotenv import load_dotenv

load_dotenv()

# The 5 files we want to re-process
TARGET_FILES = [
    "00010be40e97302e32f7545488749d96_00010be40e97302e32f7545488749d96_414265.pdf",
    "00024eea2ef9c16f3d4a8969b907f203_00024eea2ef9c16f3d4a8969b907f203_391067.pdf",
    "00049de3c6ad76e93559a6b9309c90b1_Mr Abijeet Dash 13440.pdf",
    "HHPL3178.pdf",
    "000a7854b0ed494b66770877b14606d5_000a7854b0ed494b66770877b14606d5_492761.pdf"
]

def reset_db():
    print("🧹 Connecting to DB...")
    client = pymongo.MongoClient(os.getenv("MONGO_URI"), tlsCAFile=certifi.where())
    collection = client["hotel_invoice_db"]["poc_prod_invoices"]

    print(f"🗑️  Deleting {len(TARGET_FILES)} records to simulate new uploads...")
    
    for filename in TARGET_FILES:
        mongo_id = f"job_{filename}"
        result = collection.delete_one({"_id": mongo_id})
        if result.deleted_count > 0:
            print(f"   - Deleted: {filename}")
        else:
            print(f"   - Not found (Already clean): {filename}")

    print("\n✅ DB Reset Complete. 'main_production.py' will now see these as new files.")

if __name__ == "__main__":
    reset_db()