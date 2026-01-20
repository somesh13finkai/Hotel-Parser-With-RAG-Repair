import traceback
import json
import re
from typing import Optional, Any
from pydantic import BaseModel, Field, field_validator, ValidationInfo
from dateutil import parser as date_parser
from .interfaces import IDatabase, IScout, ILLMClient, IRepairAgent
from .adapters.templates import TemplateManager 

# GST Regex Pattern (15 chars)
GST_REGEX = r"\b\d{2}[A-Z]{5}\d{4}[A-Z]{1}[A-Z\d]{1}[Z]{1}[A-Z\d]{1}\b"

# --- 1. DEFINE THE VALIDATION SCHEMA ---
class InvoiceData(BaseModel):
    # --- Identity Fields ---
    invoice_hotel_name: Optional[str] = Field(default=None, description="Name of the hotel/vendor")
    hotel_gst_number: Optional[str] = Field(default=None, description="GSTIN of the hotel (Seller)")
    hotel_address: Optional[str] = Field(default=None, description="Full address of the hotel")
    state_code: Optional[str] = Field(default=None, description="2-digit state code of the hotel")
    buyer_gst_number: Optional[str] = Field(default=None, description="GSTIN of the company paying (Buyer)")

    # --- Financial Fields ---
    total_amount: float = Field(default=0.0)
    tax_amount: float = Field(default=0.0)
    subtotal_amount: float = Field(default=0.0)
    
    # --- Expense Breakdown ---
    room_rent_amount: float = Field(default=0.0)
    food_amount: float = Field(default=0.0)
    
    # --- HSN SPECIFIC BREAKDOWN ---
    hsn_996311_amount: float = Field(default=0.0)
    hsn_996332_amount: float = Field(default=0.0)
    hsn_996331_amount: float = Field(default=0.0)
    hsn_996334_amount: float = Field(default=0.0)
    hsn_996339_amount: float = Field(default=0.0)
    hsn_996322_amount: float = Field(default=0.0)
    hsn_997212_amount: float = Field(default=0.0)

    # --- Tax Details ---
    gst_rate: float = Field(default=0.0)
    cgst_amount: float = Field(default=0.0)
    sgst_amount: float = Field(default=0.0)
    igst_amount: float = Field(default=0.0)

    # --- Metadata ---
    invoice_date: Optional[str] = Field(default=None)
    invoice_number: Optional[str] = Field(default=None)
    checkin_date: Optional[str] = Field(default=None)
    checkout_date: Optional[str] = Field(default=None)

    # --- VALIDATORS ---

    @field_validator('invoice_date', 'checkin_date', 'checkout_date', mode='before')
    def parse_indian_date(cls, v):
        """Forces DD/MM/YYYY parsing to avoid US Date confusion"""
        if not v: return None
        v_str = str(v).strip()
        try:
            # dayfirst=True forces 05/04 to be April 5th, not May 4th
            dt = date_parser.parse(v_str, dayfirst=True)
            return dt.strftime("%Y-%m-%d") # Standardize for DB
        except:
            return v_str

    @field_validator('state_code', mode='before')
    def derive_state_from_gst(cls, v, info: ValidationInfo):
        """If State Code is missing or non-numeric, extract it from the Hotel GST"""
        
        # 1. Clean the AI's input
        valid_state = None
        if v:
            clean_v = str(v).strip()
            # ONLY accept if it's 1 or 2 digits. Reject "Haryana", "Karnataka"
            if clean_v.isdigit() and len(clean_v) <= 2:
                valid_state = clean_v.zfill(2) # Turn "6" into "06"
        
        # 2. If AI gave us garbage (or nothing), steal from GST
        if not valid_state:
            data = info.data
            gst = data.get('hotel_gst_number')
            
            if gst and isinstance(gst, str):
                # Clean GST to find the first 2 digits
                clean_gst = re.sub(r'[^A-Z0-9]', '', gst.upper())
                if len(clean_gst) >= 2 and clean_gst[:2].isdigit():
                    return clean_gst[:2]
        
        return valid_state

    @field_validator('total_amount', 'tax_amount', 'subtotal_amount', 
                     'room_rent_amount', 'food_amount', 
                     'cgst_amount', 'sgst_amount', 'igst_amount', 'gst_rate',
                     'hsn_996311_amount', 'hsn_996332_amount', 'hsn_996331_amount',
                     'hsn_996334_amount', 'hsn_996339_amount', 'hsn_996322_amount', 
                     'hsn_997212_amount', mode='before')
    def clean_currency(cls, v):
        """Robust cleaner that handles None, Strings, and Symbols"""
        if v is None:
            return 0.0
            
        if isinstance(v, str):
            # 1. Lowercase
            clean = v.lower()
            # 2. Remove text
            clean = clean.replace('rs.', '').replace('rs', '').replace('inr', '')
            # 3. Remove symbols
            clean = clean.replace(',', '').replace('₹', '').replace('$', '').replace('%', '')
            # 4. Strip
            clean = clean.strip()
            
            if not clean: return 0.0
            try:
                return float(clean)
            except ValueError:
                return 0.0
        
        if isinstance(v, (int, float)):
            return float(v)
            
        return 0.0

# --- 2. PIPELINE LOGIC ---
class Pipeline:
    def __init__(self, db: IDatabase, scout: IScout, llm: ILLMClient, repair_agent: IRepairAgent):
        self.db = db
        self.scout = scout
        self.llm = llm
        self.repair_agent = repair_agent
        self.template_manager = TemplateManager(db) 

    def run(self, invoice_record):
        mongo_id = invoice_record.get("_id")
        file_url = invoice_record.get("attachment_url")
        print(f"🚀 Pipeline: {mongo_id}")

        try:
            # 1. SCOUT
            raw_text, file_bytes = self.scout.extract_text(file_url)
            
            if not file_bytes or len(file_bytes) < 100: # Less than 100 bytes is garbage
                print(f"❌ Error: File is empty or corrupt: {file_url}")
                self.db.log_failure(mongo_id, "FILE_CORRUPT_OR_EMPTY")
                return None


            # 2. HUNTER
            identified_gst = None
            custom_instructions = ""
            
            gst_candidates = re.findall(GST_REGEX, raw_text)
            if gst_candidates:
                for candidate in gst_candidates:
                    valid_gst = self.repair_agent.validate_gst(candidate)
                    if valid_gst:
                        identified_gst = valid_gst
                        print(f"🎯 Hunter identified GST: {identified_gst}")
                        break
            
            if identified_gst:
                template = self.template_manager.get_template(identified_gst)
                if template:
                    custom_instructions = f"""
                    \n*** IMPORTANT: USE THIS LEARNED STRUCTURE ***
                    This vendor typically provides these fields: {json.dumps(template)}
                    """

            # 3. EXTRACTION
            print("🧠 Phase 2: Extraction (Multimodal)...")
            
            if file_bytes:
                size_kb = len(file_bytes) / 1024
                print(f"   (Sending {size_kb:.2f} KB to Gemini...)")

            schema_keys = ", ".join(InvoiceData.model_json_schema()['properties'].keys())
            
            # --- UPDATED PROMPT FOR ACCURACY ---
            strict_prompt = f"""
            Extract invoice data into a strict JSON object.
            REQUIRED JSON KEYS: {schema_keys}

            ### CRITICAL INSTRUCTIONS
            1. **DATES (CRITICAL):** 
               - Extract all dates in the format **DD-MonthName-YYYY** (e.g., "05-Apr-2024").
               - If the document says "05/04/2024", convert it to "05-Apr-2024" ONLY IF you are sure.
               - If ambiguous, return the raw string.

            2. **IDENTITY:**
               - If "Tax Invoice" is at the top, the entity listed there is the 'hotel_gst_number'.
            
            {custom_instructions}
            """
            
            draft_json = self.llm.generate_json(strict_prompt, file_bytes)

            # 4. REPAIR (RAG)
            print("🔧 Phase 3: RAG Repair...")
            repaired_json = self.repair_agent.repair(draft_json)

            # Audit Log
            repair_audit = {}
            for key, new_val in repaired_json.items():
                old_val = draft_json.get(key)
                str_new = str(new_val).strip() if new_val is not None else ""
                str_old = str(old_val).strip() if old_val is not None else ""
                if str_new != str_old:
                    repair_audit[key] = {"original_ocr": old_val, "repaired_by_rag": new_val}
            
            if repair_audit:
                print(f"📝 Audit: Repaired {len(repair_audit)} fields.")

            # 5. LEARNING LOOP
            final_gst = repaired_json.get("hotel_gst_number")
            if not repair_audit and final_gst:
                self.template_manager.learn_template(final_gst, repaired_json)

            # 6. SCHEMA ENFORCEMENT
            print("🛡️ Phase 4: Enforcing Schema...")
            validated_object = InvoiceData(**repaired_json)
            final_clean_dict = validated_object.model_dump()



        #---------------------flagging logic--------------------------



            status = "PARSED"
            review_reasons = []

            # Rule 1: Zero Amount (Critical Failure)
            if final_clean_dict.get("total_amount", 0.0) <= 0:
                status = "NEEDS_REVIEW"
                review_reasons.append("Total Amount is 0 or missing")

            # Rule 2: Missing Identity (Compliance Failure)
            if not final_clean_dict.get("hotel_gst_number"):
                status = "NEEDS_REVIEW"
                review_reasons.append("Missing Hotel GSTIN")

            # Rule 3: Math Sanity Check (Hallucination Detection)
            # We check if (Subtotal + Tax) differs from Total by more than 1.00
            total = final_clean_dict.get("total_amount", 0.0)
            subtotal = final_clean_dict.get("subtotal_amount", 0.0)
            tax = final_clean_dict.get("tax_amount", 0.0)
            
            if total > 0 and abs((subtotal + tax) - total) > 1.0:
                status = "NEEDS_REVIEW"
                review_reasons.append(f"Math Mismatch: Sub({subtotal}) + Tax({tax}) != Total({total})")

            # Rule 4: Aggregator Suspicion (Identity Risk)
            name = str(final_clean_dict.get("invoice_hotel_name", "")).upper()
            if any(x in name for x in ["CLEARTRIP", "MAKEMYTRIP", "GOIBIBO", "YATRA"]):
                status = "NEEDS_REVIEW"
                review_reasons.append("Potential Aggregator Invoice (Identity Check Needed)")





        #----------------------------------------------------------------



            print(f"💾 Phase 5: Saving... Status: {status}")
            payload = {
                "_id": mongo_id,
                "parser_status": status,      # <--- Now dynamic
                "review_reasons": review_reasons, # <--- Why it failed
                "raw_draft_json": draft_json,      
                "parsed_json": final_clean_dict,   
                "file_url": file_url,
                "repair_audit": repair_audit
            }
            self.db.save_invoice(payload)
            return final_clean_dict

        except Exception as e:
            print(f"❌ Core Error: {e}")
            traceback.print_exc()
            self.db.log_failure(mongo_id, str(e))
            return None