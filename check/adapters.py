import os
import re
import json
import logging
import pickle
import faiss
import requests
import pdfplumber
import pytesseract
import pymongo
import certifi 
import google.generativeai as genai
import numpy as np
from io import BytesIO
from PIL import Image
from sentence_transformers import SentenceTransformer
from .interfaces import IDatabase, IScout, ILLMClient, IRepairAgent

# --- External Libraries ---
try:
    from pdf2image import convert_from_bytes
except ImportError:
    convert_from_bytes = None

try:
    from rapidfuzz import fuzz
except ImportError:
    fuzz = None

# Setup Logger
logger = logging.getLogger(__name__)

# --- 1. Cloud Storage Scout ---
class CloudStorageScout(IScout):
    def __init__(self, s3_fetcher=None, azure_fetcher=None):
        self.s3_fetcher = s3_fetcher
        self.azure_fetcher = azure_fetcher

    def extract_text(self, file_url: str):
        """
        Returns (text, bytes). Text is for GST hunting, Bytes for Gemini Vision.
        """
        file_bytes = None
        
        # --- A. HTTP/S3 Logic ---
        if file_url.startswith("http"):
            try:
                resp = requests.get(file_url, timeout=20)
                resp.raise_for_status()
                file_bytes = resp.content
            except Exception as e:
                logger.error(f"Web Download failed: {e}")

        elif "s3" in file_url and self.s3_fetcher:
            if "finkraftmain.blob.core.windows.net" in file_url:
                 file_url = file_url.replace("https://finkraftmain.blob.core.windows.net/hotel-invoice-scraped/", "s3://fink-hotel-invoice-scraped/")
            try:
                _, _, file_bytes, _ = self.s3_fetcher(file_url, return_file_bytes=True)
            except Exception as e:
                logger.error(f"S3 Fetch failed: {e}")

        # --- B. Local File Fallback ---
        elif os.path.exists(file_url):
            try:
                with open(file_url, "rb") as f:
                    file_bytes = f.read()
            except Exception as e:
                logger.error(f"Local Read failed: {e}")

        if not file_bytes:
             raise ValueError(f"Download failed for {file_url}: Received empty bytes.")

        # --- C. Text Extraction ---
        text = ""
        try:
            with pdfplumber.open(BytesIO(file_bytes)) as pdf:
                text = "\n".join([p.extract_text() or "" for p in pdf.pages])
        except Exception as e:
            logger.warning(f"pdfplumber failed: {e}")

        # --- D. OCR Fallback ---
        if len(text.strip()) < 10: 
            print("⚠️ Text is empty (Scanned?). Switching to OCR...")
            if convert_from_bytes:
                try:
                    images = convert_from_bytes(file_bytes)
                    ocr_text = ""
                    for img in images:
                        ocr_text += pytesseract.image_to_string(img) + "\n"
                    if len(ocr_text.strip()) > 10: text = ocr_text
                except Exception as e:
                    print(f"❌ pdf2image failed: {e}")

            if len(text.strip()) < 10:
                try:
                    image = Image.open(BytesIO(file_bytes))
                    text = pytesseract.image_to_string(image)
                except Exception as e:
                    logger.error(f"❌ Image OCR failed: {e}")
        
        return text, file_bytes

# --- 2.  Adapter ---
class GeminiAdapter(ILLMClient):
    def __init__(self, api_key: str, model_name="gemini-2.5-flash"):
        genai.configure(api_key=api_key)
        self.model = genai.GenerativeModel(model_name)

    def generate_json(self, prompt: str, content_input) -> dict:
        """
        Accepts either String (Text) or Bytes (Image/PDF) for Vision.
        """
        try:
            content_parts = [prompt]

            if isinstance(content_input, bytes):
                # Gemini Vision Input
                doc_blob = {"mime_type": "application/pdf", "data": content_input}
                content_parts.append(doc_blob)
            else:
                # Text Input
                content_parts.append(f"\n\nDATA CONTEXT:\n{content_input}")

            content_parts.append("\n\nReturn valid JSON only.")
            
            response = self.model.generate_content(content_parts)
            clean_text = response.text.replace('```json', '').replace('```', '').strip()
            return json.loads(clean_text)
        except Exception as e:
            return {"error": str(e), "raw": response.text if 'response' in locals() else ""}

# --- 3. Mongo Adapter ---
class MongoAdapter(IDatabase):
    def __init__(self, uri, db_name, collection_name):
        self.client = pymongo.MongoClient(uri, tlsCAFile=certifi.where(), tlsAllowInvalidCertificates=True)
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
                "invoice_hotel_name": final_parsed.get("invoice_hotel_name"),
                "hotel_gst_number": final_parsed.get("hotel_gst_number"),
                "buyer_gst_number": final_parsed.get("buyer_gst_number"),
                "total_amount": final_parsed.get("total_amount"),
                "invoice_date": final_parsed.get("invoice_date"),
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

# --- 4. Template Manager (MISSING CLASS RESTORED) ---
class TemplateManager:
    def __init__(self, db_adapter):
        self.collection = db_adapter.db["vendor_templates"]

    def get_template(self, gst_number):
        if not gst_number: return None
        template_doc = self.collection.find_one({"_id": gst_number})
        if template_doc:
            return template_doc.get("template_structure")
        return None

    def learn_template(self, gst_number, final_data):
        if not gst_number: return
        template_structure = {}
        for k, v in final_data.items():
            if v not in [None, "", 0, 0.0]:
                template_structure[k] = "EXTRACT_THIS"

        payload = {
            "_id": gst_number,
            "template_structure": template_structure,
            "updated_at": "NOW" 
        }
        self.collection.update_one({"_id": gst_number}, {"$set": payload}, upsert=True)

# --- 5. RAG Repair Adapter (Merged Version) ---
class RAGRepairAgent(IRepairAgent):
    def __init__(self, vector_db_path, metadata_path, embedding_model_name, gemini_key, repair_fields=None):
        self.vector_db_path = vector_db_path
        self.metadata_path = metadata_path
        self.embedding_model_name = embedding_model_name
        self.gemini_key = gemini_key
        self.repair_fields = repair_fields or ["hotel_gst_number", "hotel_address"]
        self.model = None
        self.index = None
        self.metadata = None
        self.gst_index = {} 
        self._load_resources()

        # Thresholds
        self.VECTOR_HIGH_CONFIDENCE = 0.85
        self.VECTOR_MID_CONFIDENCE = 0.60
        self.FUZZY_NAME_MATCH_THRESHOLD = 85 
        self.FORCE_FIX_THRESHOLD = 0.90 

    def _load_resources(self):
        if os.path.exists(self.vector_db_path) and os.path.exists(self.metadata_path):
            print("🧠 Loading RAG Resources...")
            self.model = SentenceTransformer(self.embedding_model_name)
            self.index = faiss.read_index(self.vector_db_path)
            with open(self.metadata_path, "rb") as f:
                self.metadata = pickle.load(f)
            
            print("📖 Building GST Lookup Index...")
            for item in self.metadata:
                gst = self._clean_value(item.get("hotel_gst_number")) or self._clean_value(item.get("hotel_gst"))
                if gst:
                    clean_gst = re.sub(r'[^A-Z0-9]', '', gst.upper())
                    if len(clean_gst) > 5:
                        self.gst_index[clean_gst] = item
            print(f"📖 Indexed {len(self.gst_index)} GSTs.")
        else:
            print("⚠️ RAG Artifacts not found. Repair Agent will pass-through.")

    def _normalize_text(self, text):
        if not isinstance(text, str): return ""
        text = text.lower()
        noise_words = ["gstin", "ph:", "phone", "email", "tel", "fax", "mob", "invoice", "bill to", "ship to"]
        for word in noise_words:
            text = text.replace(word, "")
        text = re.sub(r'[^a-z0-9\s]', ' ', text)
        return re.sub(r'\s+', ' ', text).strip()

    def _clean_value(self, val):
        if not val: return None
        s = str(val).strip()
        if s.lower() in ['nan', 'none', 'null', '', 'nat', 'n/a']: return None
        if len(s) == 15:
            prefix = s[:2].replace('O', '0').replace('o', '0')
            suffix = s[2:]
            s = prefix + suffix
        return s

    def validate_gst(self, raw_gst):
        if not raw_gst: return None
        clean_gst = self._clean_value(raw_gst)
        if not clean_gst: return None
        lookup_key = re.sub(r'[^A-Z0-9]', '', clean_gst.upper())
        if lookup_key in self.gst_index:
            master_entry = self.gst_index[lookup_key]
            return self._clean_value(master_entry.get("hotel_gst_number")) or self._clean_value(master_entry.get("hotel_gst"))
        return clean_gst

    def _to_float(self, val):
        try:
            if not val: return 0.0
            clean = str(val).replace(",", "").replace("$", "").replace("₹", "").strip()
            return float(clean)
        except: return 0.0

    def _deep_find(self, data, target_keys):
        if isinstance(data, dict):
            for k, v in data.items():
                if k.lower() in target_keys: return v
                if isinstance(v, (dict, list)):
                    found = self._deep_find(v, target_keys)
                    if found: return found
        elif isinstance(data, list):
            for item in data:
                found = self._deep_find(item, target_keys)
                if found: return found
        return None

    def _get_best_valid_match(self, parsed_json):
        if not self.index: return None, 0
        try:
            name = (self._deep_find(parsed_json, ["invoice_hotel_name", "vendor_name", "hotel_name"]) or "")
            gst_raw = (self._deep_find(parsed_json, ["hotel_gst_number", "gst_number", "gstin"]) or "")
            addr = (self._deep_find(parsed_json, ["hotel_address", "address"]) or "")
            
            if gst_raw:
                clean_draft_gst = re.sub(r'[^A-Z0-9]', '', str(gst_raw).upper())
                if len(clean_draft_gst) > 5 and clean_draft_gst in self.gst_index:
                    logger.info(f"💎 DIAMOND MATCH: Found GST {clean_draft_gst}!")
                    return self.gst_index[clean_draft_gst], 1.0

            clean_name = self._normalize_text(name)
            clean_gst = self._normalize_text(gst_raw)
            clean_addr = self._normalize_text(addr)
            search_query = f"{clean_name} {clean_name} {clean_name} {clean_gst} {clean_addr}".strip()
            
            if len(search_query) < 3: return None, 0

            query_vector = self.model.encode([search_query])
            faiss.normalize_L2(query_vector)
            distances, indices = self.index.search(query_vector, k=5)
            if indices[0][0] != -1: return self.metadata[indices[0][0]], distances[0][0]
            return None, 0

        except Exception as e: return None, 0

    def _audit_and_fix_math(self, data):
        try:
            subtotal = self._to_float(self._deep_find(data, ["subtotal_amount", "subtotal"]))
            tax = self._to_float(self._deep_find(data, ["tax_amount", "total_tax_amount", "tax"]))
            total = self._to_float(self._deep_find(data, ["total_amount", "grand_total", "total"]))
            extracted_rate = self._to_float(data.get("gst_rate", 0))

            if total > 0 and abs((subtotal + tax) - total) < 1.5:
                return data 

            if total == 0 and subtotal > 0:
                if tax > 0: new_total = subtotal + tax
                elif extracted_rate > 0: new_total = subtotal * (1 + (extracted_rate / 100))
                else: return data
                data["total_amount"] = str(round(new_total, 2))
                return data

            expected_total = subtotal + tax
            if expected_total > 0:
                ratio = total / expected_total
                if 95 < ratio < 105: 
                    data["total_amount"] = str(round(total / 100, 2))
                    return data
        except: pass
        return data

    def _resolve_identities(self, parsed_json):
        extracted_hotel_gst = self._clean_value(parsed_json.get("hotel_gst_number"))
        extracted_buyer_gst = self._clean_value(parsed_json.get("buyer_gst_number"))
        
        candidates = []
        if extracted_hotel_gst: candidates.append(extracted_hotel_gst)
        if extracted_buyer_gst: candidates.append(extracted_buyer_gst)
        
        confirmed_hotel_gst = None
        confirmed_buyer_gst = None
        
        for gst in candidates:
            clean_gst = re.sub(r'[^A-Z0-9]', '', gst.upper())
            if clean_gst in self.gst_index:
                confirmed_hotel_gst = gst
                break
        
        if confirmed_hotel_gst:
            for gst in candidates:
                if gst != confirmed_hotel_gst:
                    confirmed_buyer_gst = gst
                    break
            if confirmed_hotel_gst != extracted_hotel_gst:
                logger.info(f"🔄 SWAP DETECTED via DB LookUp! Correcting Hotel GST to {confirmed_hotel_gst}")
                parsed_json["hotel_gst_number"] = confirmed_hotel_gst
                parsed_json["buyer_gst_number"] = confirmed_buyer_gst
        return parsed_json

    def _sanitize_master_data(self, master):
        """Removes newlines and unnecessary whitespace from master data values."""
        clean_master = {}
        for k, v in master.items():
            if v:
                clean_val = str(v).replace('\n', ' ').replace('\r', ' ')
                clean_val = re.sub(r'\s+', ' ', clean_val).strip()
                clean_master[k] = clean_val
        return clean_master

    def repair(self, parsed_json: dict) -> dict:
        if not self.index: return parsed_json

        parsed_json = self._resolve_identities(parsed_json)
        match_metadata, vector_score = self._get_best_valid_match(parsed_json)

        is_valid_match = False
        is_diamond_override = False 
        
        if match_metadata:
            draft_gst = self._clean_value(parsed_json.get("hotel_gst_number"))
            master_gst = self._clean_value(match_metadata.get("hotel_gst_number")) or self._clean_value(match_metadata.get("hotel_gst"))
            
            if draft_gst and master_gst and draft_gst.upper().strip() == master_gst.upper().strip():
                is_valid_match = True
                is_diamond_override = True
                logger.info(f"💎 Diamond Override: Trusting GST {master_gst} completely.")
            else:
                draft_name = str(parsed_json.get("invoice_hotel_name", ""))
                master_name = str(match_metadata.get("invoice_hotel_name") or match_metadata.get("hotel_name") or "")
                
                fuzzy_score = 0
                if fuzz:
                    fuzzy_score = fuzz.ratio(draft_name.lower(), master_name.lower())

                if vector_score >= self.VECTOR_HIGH_CONFIDENCE:
                    is_valid_match = True
                elif vector_score >= self.VECTOR_MID_CONFIDENCE and fuzzy_score >= self.FUZZY_NAME_MATCH_THRESHOLD:
                    is_valid_match = True
                    logger.info(f"🛟 Rescued by Fuzzy Match ({fuzzy_score})!")
                
                if is_valid_match:
                    draft_tokens = set(draft_name.lower().split())
                    master_tokens = set(master_name.lower().split())
                    if draft_tokens and master_tokens:
                        token_overlap = len(draft_tokens & master_tokens)
                        if token_overlap == 0:
                            logger.warning(f"⚠️ Blocked: Draft '{draft_name}' != Master '{master_name}'")
                            is_valid_match = False

        if is_valid_match and match_metadata:
            master = {
                "invoice_hotel_name": self._clean_value(match_metadata.get('invoice_hotel_name') or match_metadata.get('hotel_name')),
                "hotel_gst_number": self._clean_value(match_metadata.get('hotel_gst_number') or match_metadata.get('hotel_gst')),
                "hotel_address": self._clean_value(match_metadata.get('hotel_address')),
                "state_code": self._clean_value(match_metadata.get('state_code'))
            }

            logger.info(f"🔍 RAG Repairing using Master: {master['invoice_hotel_name']}")
            
            # Use the Sanitized Audit Call (Softer Prompt)
            repaired_json = self._call_audit_llm(parsed_json, master)

            if vector_score >= self.FORCE_FIX_THRESHOLD or is_diamond_override:
                for field in self.repair_fields:
                    if master.get(field): repaired_json[field] = master[field]
                if is_diamond_override and master.get("invoice_hotel_name"):
                     repaired_json["invoice_hotel_name"] = master["invoice_hotel_name"]
            
            return self._audit_and_fix_math(repaired_json)
        
        return parsed_json

    def _call_audit_llm(self, draft, master):
        genai.configure(api_key=self.gemini_key)
        model = genai.GenerativeModel("gemini-2.5-flash")
        
        # 1. Clean the Master Data (Remove \n)
        clean_master_for_prompt = self._sanitize_master_data(master)
        fields_str = ", ".join(self.repair_fields)
        
        # 2. Softer Prompt
        prompt = f"""
        ### ROLE
        You are a Forensic Invoice Auditor.
        
        ### MASTER RECORD (Trusted Truth)
        {json.dumps(clean_master_for_prompt)}

        ### DRAFT INVOICE (Suspect OCR)
        {json.dumps(draft)}

        ### STRICT RULES
        1. **Priority Overwrite**: For fields **[{fields_str}]**, IF the Master Record contains a value, you MUST overwrite the Draft value.
        2. **Preserve OCR**: IF the Master Record does NOT contain a value for a field, KEEP the value found in the Draft Invoice. Do not set it to null.
        3. **Financial Logic**: Check if `subtotal + tax = total`. Fix obvious decimal misplacements.
        4. **Safety**: Do not invent data.

        ### OUTPUT
        Return a SINGLE JSON OBJECT.
        """
        try:
            response = model.generate_content(prompt)
            clean_text = response.text.replace("```json", "").replace("```", "").strip()
            res = json.loads(clean_text)
            if "repaired_data" in res: return res["repaired_data"]
            return res
        except: return draft