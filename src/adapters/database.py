import pymongo
import certifi
from ..interfaces import IDatabase # Note the double dot (..) to go up one level

class MongoAdapter(IDatabase):
    def __init__(self, uri, db_name, collection_name):
        self.client = pymongo.MongoClient(
            uri, 
            tlsCAFile=certifi.where(),
            tlsAllowInvalidCertificates=True 
        )
        self.db = self.client[db_name]
        self.collection = self.db[collection_name]

    def save_invoice(self, data: dict):
        mongo_id = data.get("_id")
        final_parsed = data.get("parsed_json", {})
        raw_draft = data.get("raw_draft_json", {})
        repair_log = data.get("repair_audit", {})
        file_url = data.get("file_url", "")
        
        update_payload = {
            "$set": {
                "parser_status": "PARSED",
                "source_file_link": file_url,
                "final_repaired_data": final_parsed,
                "raw_extraction_before_repair": raw_draft,
                "rag_repair_log": repair_log, 
                
                # Indexing Fields
                "invoice_hotel_name": final_parsed.get("invoice_hotel_name"),
                "hotel_gst_number": final_parsed.get("hotel_gst_number"),
                "buyer_gst_number": final_parsed.get("buyer_gst_number"),
                "total_amount": final_parsed.get("total_amount"),
                "invoice_date": final_parsed.get("invoice_date"),

                # HSN Breakup
                "hsn_breakup": {
                    "996311": final_parsed.get("hsn_996311_amount", 0),
                    "996332": final_parsed.get("hsn_996332_amount", 0),
                    "996331": final_parsed.get("hsn_996331_amount", 0),
                    "996334": final_parsed.get("hsn_996334_amount", 0),
                    "996339": final_parsed.get("hsn_996339_amount", 0),
                    "996322": final_parsed.get("hsn_996322_amount", 0),
                    "997212": final_parsed.get("hsn_997212_amount", 0),
                }
            }
        }
        
        if mongo_id:
            self.collection.update_one({"_id": mongo_id}, update_payload, upsert=True)
            print(f"✅ Updated Mongo Doc: {mongo_id}")

    def log_failure(self, mongo_id: str, error_msg: str):
        if mongo_id:
            self.collection.update_one(
                {"_id": mongo_id},
                {"$set": {"parser_status": "AI_PARSER_FAILED", "error_log": error_msg}},
                upsert=True
            )