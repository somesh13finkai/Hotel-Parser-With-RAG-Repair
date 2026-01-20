import os
import re
import json
import logging
import pickle
import faiss
import numpy as np
from google import genai
from google.genai import types
from sentence_transformers import SentenceTransformer
from ..interfaces import IRepairAgent

# Optional fuzzy matching for internal logic
try:
    from rapidfuzz import fuzz
except ImportError:
    fuzz = None

logger = logging.getLogger(__name__)

class RAGRepairAgent(IRepairAgent):
    def __init__(self, vector_dir, embedding_model_name, gemini_key, repair_fields=None):
        """
        vector_dir: Folder containing name_vector_store.faiss, addr_vector_store.faiss, metadata.pkl
        """
        self.vector_dir = vector_dir
        self.embedding_model_name = embedding_model_name
        self.gemini_key = gemini_key
        
        # --- CONFIG: WEIGHTS & THRESHOLDS ---
        # Name is the strongest signal (70%). Address is validator (30%).
        self.WEIGHT_NAME = 0.70 
        self.WEIGHT_ADDR = 0.30
        
        # Combined score must be > 75% to be considered a match
        self.FINAL_MATCH_THRESHOLD = 0.75  
        
        # Fields allowed to be repaired (Identity + Compliance only)
        default_fields = ["hotel_gst_number", "hotel_address", "invoice_hotel_name", "state_code"]
        self.repair_fields = repair_fields or default_fields
        
        self.model = None
        self.name_index = None
        self.addr_index = None
        self.metadata = None
        self.gst_index = {} 
        
        self._load_resources()

    def _load_resources(self):
        # Paths
        name_idx_path = os.path.join(self.vector_dir, "name_vector_store.faiss")
        addr_idx_path = os.path.join(self.vector_dir, "addr_vector_store.faiss")
        meta_path = os.path.join(self.vector_dir, "metadata.pkl")

        if os.path.exists(name_idx_path) and os.path.exists(meta_path):
            print("🧠 Loading Multi-Vector RAG Resources...")
            try:
                self.model = SentenceTransformer(self.embedding_model_name)
                
                # Load BOTH indices
                self.name_index = faiss.read_index(name_idx_path)
                self.addr_index = faiss.read_index(addr_idx_path)
                
                with open(meta_path, "rb") as f:
                    self.metadata = pickle.load(f)
                
                # Build GST Lookup (Diamond Match)
                print("💎 Building GST Diamond Index...")
                for item in self.metadata:
                    gst = self._clean_value(item.get("hotel_gst_number") or item.get("hotel_gst"))
                    if gst:
                        # Clean: Remove non-alphanumeric, uppercase
                        clean_gst = re.sub(r'[^A-Z0-9]', '', gst.upper())
                        if len(clean_gst) > 5:
                            self.gst_index[clean_gst] = item
                print(f"✅ Loaded {len(self.gst_index)} GST records.")
            except Exception as e:
                logger.error(f"❌ Failed to load RAG resources: {e}")
        else:
            print("⚠️ RAG Artifacts missing. Repair Agent will be passive.")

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
        if s.lower() in ['nan', 'none', 'null', '', 'na', 'n/a']: return None
        return s

    def _deep_find(self, data, target_keys):
        """Helper to find keys in nested JSON"""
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

    def _repair_gst_typos(self, gst):
        """Basic Regex fix for GST typos"""
        if not gst or len(gst) < 10: return gst
        gst = gst.upper().replace(' ', '')
        if len(gst) >= 15:
            gst_list = list(gst)
            # Fix State Code (0-1)
            for i in [0, 1]:
                if gst_list[i] == 'O': gst_list[i] = '0'
                elif gst_list[i] == 'I': gst_list[i] = '1'
                elif gst_list[i] == 'Z': gst_list[i] = '2'
                elif gst_list[i] == 'B': gst_list[i] = '8'
            # Fix Entity Code (12)
            if gst_list[12] == 'O': gst_list[12] = '0'
            elif gst_list[12] == 'I': gst_list[12] = '1'
            elif gst_list[12] == 'Z': gst_list[12] = '2'
            return "".join(gst_list)
        return gst

    def validate_gst(self, raw_gst):
        """
        Called by Core Pipeline (Hunter Phase).
        Checks if a Regex-found GST is valid or in our DB.
        """
        if not raw_gst: return None
        clean_gst = re.sub(r'[^A-Z0-9]', '', str(raw_gst).upper())
        # 1. Fast DB Lookup
        if clean_gst in self.gst_index:
            item = self.gst_index[clean_gst]
            return self._clean_value(item.get("hotel_gst_number")) or clean_gst
        # 2. Try Fixing Typos
        fixed_gst = self._repair_gst_typos(raw_gst)
        clean_fixed = re.sub(r'[^A-Z0-9]', '', fixed_gst.upper())
        if clean_fixed in self.gst_index:
             item = self.gst_index[clean_fixed]
             return self._clean_value(item.get("hotel_gst_number")) or clean_fixed
        # 3. Structural Check
        if len(clean_gst) >= 15: return clean_gst
        return None

    def _get_best_valid_match(self, parsed_json):
        if not self.name_index: return None, 0

        # 1. Extract Query Data
        draft_name = (self._deep_find(parsed_json, ["invoice_hotel_name", "vendor_name", "hotel_name"]) or "").strip()
        draft_addr = (self._deep_find(parsed_json, ["hotel_address", "address"]) or "").strip()
        draft_gst  = (self._deep_find(parsed_json, ["hotel_gst_number", "gst_number", "gstin"]) or "").strip()

        # --- DIAMOND CHECK (Pre-Vector Exact Match) ---
        if draft_gst:
            clean_gst = re.sub(r'[^A-Z0-9]', '', draft_gst.upper())
            # Try exact match first
            if len(clean_gst) > 5 and clean_gst in self.gst_index:
                logger.info(f"💎 DIAMOND MATCH: Exact GST found {clean_gst}")
                return self.gst_index[clean_gst], 1.0
            
            # Try typo-fixed match
            fixed_gst = self._repair_gst_typos(draft_gst)
            clean_fixed = re.sub(r'[^A-Z0-9]', '', fixed_gst.upper())
            if clean_fixed in self.gst_index:
                logger.info(f"💎 DIAMOND MATCH (Fixed Typo): {clean_fixed}")
                return self.gst_index[clean_fixed], 1.0

        # If name is too short, vector search is dangerous. Skip it.
        if len(draft_name) < 3: return None, 0

        # 2. ENCODE QUERIES
        # We generate two separate vectors
        name_vec = self.model.encode([self._normalize_text(draft_name)])
        faiss.normalize_L2(name_vec)
        
        # If address is missing, query with empty string (will result in low address score)
        addr_vec = self.model.encode([self._normalize_text(draft_addr)])
        faiss.normalize_L2(addr_vec)

        # 3. PARALLEL SEARCH
        # Get top 20 candidates for NAME
        D_name, I_name = self.name_index.search(name_vec, k=20)
        
        # Get top 20 candidates for ADDRESS
        D_addr, I_addr = self.addr_index.search(addr_vec, k=20)

        # 4. SCORE FUSION (The Bento Box Logic)
        candidate_scores = {}

        # Process Name Results (Weight: 0.7)
        for rank, idx in enumerate(I_name[0]):
            if idx == -1: continue
            score = float(D_name[0][rank]) # 0.0 to 1.0
            candidate_scores[idx] = candidate_scores.get(idx, 0) + (score * self.WEIGHT_NAME)

        # Process Address Results (Weight: 0.3)
        for rank, idx in enumerate(I_addr[0]):
            if idx == -1: continue
            score = float(D_addr[0][rank])
            candidate_scores[idx] = candidate_scores.get(idx, 0) + (score * self.WEIGHT_ADDR)

        # 5. FIND WINNER
        best_idx = -1
        best_score = 0.0

        for idx, score in candidate_scores.items():
            if score > best_score:
                best_score = score
                best_idx = idx

        # 6. FINAL VALIDATION (State Code Guardrail)
        if best_idx != -1 and best_score > self.FINAL_MATCH_THRESHOLD:
            candidate = self.metadata[best_idx]
            
            # Check for Cross-State Hallucinations
            draft_state = parsed_json.get("state_code")
            cand_state = candidate.get("state_code") or candidate.get("hotel_state_code")
            
            # If draft has a valid state code, enforce it
            if draft_state and cand_state:
                d_s = str(draft_state).strip().zfill(2)
                c_s = str(cand_state).strip().zfill(2)
                
                # Only check if both look like valid 2-digit numbers
                if d_s.isdigit() and c_s.isdigit() and len(d_s)==2 and len(c_s)==2:
                    if d_s != c_s:
                        logger.info(f"❌ State Mismatch (Draft: {d_s} vs DB: {c_s}). Rejecting match.")
                        return None, 0

            return candidate, best_score

        return None, 0

    def _sanitize_master_data(self, master):
        """Basic cleaning of Master Data before sending to LLM"""
        clean_master = {}
        for k, v in master.items():
            if v:
                # Replace newlines with spaces immediately
                clean_val = str(v).replace('\n', ' ').replace('\r', '').strip()
                # Remove multiple spaces
                clean_val = re.sub(r'\s+', ' ', clean_val)
                clean_master[k] = clean_val
        return clean_master

    def _call_audit_llm(self, draft, master):
        # Initialize Gemini Client
        client = genai.Client(api_key=self.gemini_key)
        
        clean_master = self._sanitize_master_data(master)
        
        # --- FORMATTING-FOCUSED PROMPT ---
        prompt = f"""
        ### ROLE
        You are a GST Reconciliation & Data Hygiene Officer.

        ### INPUTS
        1. **DRAFT INVOICE (Evidence):** {json.dumps(draft)}
        2. **MASTER RECORD (Vendor Identity):** {json.dumps(clean_master)}

        ### OBJECTIVE
        Standardize the **Vendor Identity** (GSTIN, Name, Address) using the Master Record while ensuring the output is CLEAN and FORMATTED.
        **PRESERVE** the Transaction Details (Invoice #, Date, Amount) exactly as they appear in the Draft.

        ### 🔒 STRICT PROTECTION RULES (DO NOT TOUCH)
        1. **Invoice Number:** NEVER change or guess this. Keep exactly as found in Draft.
        2. **Dates:** NEVER change the Invoice Date. Keep exactly as found in Draft.
        3. **Amounts:** NEVER change Total Amount or Tax Amounts. Keep exactly as found in Draft.

        ### ✨ FORMATTING & HYGIENE RULES (CRITICAL)
        1. **Clean Text:** Remove all `\\n` (newlines), `\\r`, extra spaces, and weird OCR symbols (e.g., `|`, `_`).
        2. **Addresses:** Format addresses as a single, clean line. Remove duplicate city names.
        3. **Names:** Use Title Case for Hotel Names (e.g., "Holiday Inn" not "HOLIDAY INN").
        4. **Validation:** If the Master Record contains garbage (e.g., "Address: NULL"), DO NOT use it. Keep the Draft value.

        ### 🛠️ REPAIR LOGIC
        - If Draft GSTIN is missing/wrong -> Use Master GSTIN.
        - If Draft Name/Address is missing -> Use Master Name/Address (Cleaned).
        - If Draft Name/Address is messy -> Replace with Master Name/Address (Cleaned).

        ### OUTPUT
        Return a SINGLE valid JSON OBJECT containing the merged and cleaned data.
        """
        
        try:
            response = client.models.generate_content(
                model="gemini-2.0-flash",
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1
                )
            )
            
            if not response.text: return draft
            
            clean_text = response.text.replace("```json", "").replace("```", "").strip()
            res = json.loads(clean_text)
            
            if isinstance(res, list):
                if len(res) > 0: res = res[0]
                else: return draft
                
            if "repaired_data" in res: return res["repaired_data"]
            return res

        except Exception as e:
            logger.error(f"RAG Audit LLM Failed: {e}")
            return draft

    def _guard_against_aggregators(self, parsed_json):
        """Prevents Aggregators (MMT/Goibibo) from masking as Hotels"""
        AGGREGATORS = ["CLEARTRIP", "MAKEMYTRIP", "GOIBIBO", "YATRA", "AGODA", "BOOKING.COM", "EXPEDIA"]
        
        current_name = str(parsed_json.get("invoice_hotel_name", "")).upper()
        
        # Case 1: Vendor Name is Aggregator
        if any(agg in current_name for agg in AGGREGATORS):
            logger.warning(f"🛡️ Aggregator Detected as Vendor: {current_name}")
            
            # Check if the "Buyer" slot actually holds the real hotel
            buyer_gst = self._clean_value(parsed_json.get("buyer_gst_number"))
            
            if buyer_gst:
                repaired_buyer_gst = self._repair_gst_typos(buyer_gst)
                clean_buyer_gst = re.sub(r'[^A-Z0-9]', '', repaired_buyer_gst.upper())
                
                real_hotel = None
                if clean_buyer_gst in self.gst_index:
                    real_hotel = self.gst_index[clean_buyer_gst]
                
                if real_hotel:
                    logger.info(f"🔄 SWAP FIX: Found real hotel GST {repaired_buyer_gst} in Buyer Slot. Swapping!")
                    parsed_json["hotel_gst_number"] = repaired_buyer_gst
                    parsed_json["buyer_gst_number"] = None 
                    parsed_json["invoice_hotel_name"] = real_hotel.get("invoice_hotel_name") or real_hotel.get("hotel_name")
                    parsed_json["hotel_address"] = real_hotel.get("hotel_address")
                    parsed_json["state_code"] = real_hotel.get("state_code")

        return parsed_json

    def _resolve_identities(self, parsed_json):
        """Standard Identity Resolution"""
        extracted_gst = self._clean_value(parsed_json.get("hotel_gst_number"))
        if extracted_gst:
            # Fix typos first
            fixed_gst = self._repair_gst_typos(extracted_gst)
            parsed_json["hotel_gst_number"] = fixed_gst
        return parsed_json

    def _audit_and_fix_math(self, data):
        """Re-calculates totals to ensure sanity"""
        try:
            def to_float(val):
                if isinstance(val, (float, int)): return float(val)
                try: 
                    clean = str(val).replace(",", "").replace("₹", "").strip()
                    return float(clean)
                except: return 0.0
            
            subtotal = to_float(data.get("subtotal_amount"))
            tax = to_float(data.get("tax_amount"))
            total = to_float(data.get("total_amount"))
            
            # 1. Total Missing Check
            if total == 0 and subtotal > 0:
                if tax > 0:
                    data["total_amount"] = subtotal + tax
                elif data.get("gst_rate"):
                    rate = to_float(data.get("gst_rate"))
                    data["total_amount"] = subtotal * (1 + (rate/100))
                return data

            # 2. Total Mismatch Check (Allow 1.5 variance for rounding)
            if total > 0 and abs((subtotal + tax) - total) > 1.5:
                # If Subtotal + Tax is very distinct from Total, do we fix Total or Tax?
                # Usually we trust Subtotal + Tax
                if subtotal > 0 and tax > 0:
                    pass 
                
            return data
        except Exception: 
            return data

    def repair(self, parsed_json: dict) -> dict:
        if not self.name_index: return parsed_json
        
        # 1. Identity Guards
        parsed_json = self._resolve_identities(parsed_json)
        parsed_json = self._guard_against_aggregators(parsed_json)
        
        # 2. Multi-Vector Search
        match_metadata, score = self._get_best_valid_match(parsed_json)

        should_repair = False
        is_diamond_match = (score == 1.0)
        
        if match_metadata:
            if is_diamond_match:
                logger.info(f"💎 Diamond Match. Validating gaps...")
                should_repair = True
            elif score > self.FINAL_MATCH_THRESHOLD:
                logger.info(f"✅ Strong Hybrid Match ({score:.2f}). Validating gaps...")
                should_repair = True
            else:
                logger.info(f"❌ Match Score too low ({score:.2f}). Skipping RAG.")

        if should_repair and match_metadata:
            master = {
                "invoice_hotel_name": self._clean_value(match_metadata.get('invoice_hotel_name') or match_metadata.get('hotel_name')),
                "hotel_gst_number": self._clean_value(match_metadata.get('hotel_gst_number') or match_metadata.get('hotel_gst')),
                "hotel_address": self._clean_value(match_metadata.get('hotel_address')),
                "state_code": self._clean_value(match_metadata.get('state_code'))
            }

            # STEP 1: INITIALIZE PAYLOAD
            data_for_llm = parsed_json.copy()

            # STEP 2: GAP FILLING
            for field in self.repair_fields:
                curr_val = data_for_llm.get(field)
                master_val = master.get(field)
                if not curr_val or str(curr_val).strip() == "":
                    if master_val:
                        data_for_llm[field] = master_val

            # STEP 3: DIAMOND MATCH & AGGREGATOR GUARD
            if is_diamond_match:
                master_name = master.get("invoice_hotel_name", "")
                draft_name = parsed_json.get("invoice_hotel_name", "")
                
                similarity = 0
                if fuzz and draft_name and master_name:
                    similarity = fuzz.ratio(draft_name.lower(), master_name.lower())
                
                # --- THE FIX IS HERE ---
                # RAISED THRESHOLD: 40 -> 85
                # We only allow the DB to overwrite the Name if it is ALMOST IDENTICAL.
                # "Hotel Raman" vs "Hotel Repose" (~60%) -> WILL NOW FAIL this check.
                # "Holiday Inn" vs "Holiday Inn Pvt Ltd" (~90%) -> Will PASS and standardize.
                
                if similarity < 85 and draft_name:
                    logger.warning(f"⚠️ Aggregator GST suspected! Draft: '{draft_name}' vs Master: '{master_name}' (Sim: {similarity}). Keeping Draft Name.")
                    
                    # BLINDFOLD THE LLM: 
                    # Don't let it see the wrong name/address from the DB
                    master["invoice_hotel_name"] = None 
                    master["hotel_address"] = None
                    
                    # Force keep the OCR Name
                    data_for_llm["invoice_hotel_name"] = draft_name
                else:
                    if master_name:
                        data_for_llm["invoice_hotel_name"] = master_name
                    if master.get("hotel_address"):
                        data_for_llm["hotel_address"] = master["hotel_address"]

            # Final Intelligent Merge via LLM
            repaired_json = self._call_audit_llm(data_for_llm, master)
            return self._audit_and_fix_math(repaired_json)
        
        return self._audit_and_fix_math(parsed_json)