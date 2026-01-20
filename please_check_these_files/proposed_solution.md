Here is the complete solution in a single reference document.

RAG Repair Logic Fixes: "Overwrite" vs. "Gap-Filling"
1. The Core Issue

The system was previously running in "Overwrite Mode". It blindly trusted the Vector Database (Master Records) over the actual invoice document. If a "similar" hotel was found in the DB, the code forced the DB's address and name onto the new invoice, disregarding the OCR data.

2. The Solution Strategy

We are shifting the system to "Gap-Filling Mode".

Trust the Document First: If the OCR extracts a valid string, keep it.

Use DB for Gaps: Only use the Vector DB to fill fields that are null, None, or empty.

Strict Prompting: Instruct the LLM that the "Draft" (OCR) is the evidence and the "Master" (DB) is just historical context.

3. Implementation Steps

All changes are located in src/adapters/rag.py.

Step 1: Raise the Confidence Threshold

We need to stop "weak" matches (e.g., same state, different hotel) from triggering the repair logic.

Location: __init__ method

code
Python
download
content_copy
expand_less
# CHANGE: Raise threshold from 0.70 to 0.85
self.FORCE_FIX_THRESHOLD = 0.85
Step 2: Fix Scoring Logic (Stop Over-weighting State Codes)

Previously, a matching State Code gave +40 points, which made totally different hotels look like matches just because they were in the same state.

Location: _calculate_hybrid_score method

code
Python
download
content_copy
expand_less
def _calculate_hybrid_score(self, draft, candidate):
    score = 0
    
    # ... (Keep existing State extraction logic) ...

    # --- UPDATED SCORING LOGIC ---
    if draft_state and cand_state:
        if draft_state == cand_state:
            # FIX: Reduced bonus from +40 to +10. 
            # Matching state is a basic requirement, not a strong signal of identity.
            score += 10 
        else:
            # Penalty remains high. Wrong state = Wrong Hotel.
            score -= 300 
    
    # ... (Keep name/gst match logic) ...

    return score
Step 3: Rewrite the LLM Prompt

We must change the LLM's "Role" from an Auditor (who enforces rules) to a Reconciler (who looks at evidence).

Location: _call_audit_llm method

code
Python
download
content_copy
expand_less
def _call_audit_llm(self, draft, master):
    client = genai.Client(api_key=self.gemini_key)
    clean_master_for_prompt = self._sanitize_master_data(master)
    
    # --- NEW PROMPT ---
    prompt = f"""
    ### ROLE
    You are a Data Reconciliation Agent.

    ### INPUTS
    1. **DRAFT INVOICE (Evidence from Document):** 
       {json.dumps(draft)}
    2. **MASTER RECORD (Historical Data):** 
       {json.dumps(clean_master_for_prompt)}

    ### CRITICAL INSTRUCTIONS
    1. **TRUST THE EVIDENCE:** The DRAFT INVOICE comes from the actual file. If the DRAFT has a valid, specific value (e.g., a specific address or updated name), **KEEP THE DRAFT VALUE**.
    2. **WHEN TO REPAIR:** Only use the MASTER RECORD if the DRAFT value is:
       - Missing (null/empty)
       - Generic (e.g., "Hotel", "Tax Invoice")
       - Clearly corrupted (e.g., "H0tel Mumbai")
    3. **DO NOT OVERWRITE VALID DATA:** Do not change a valid address on the Draft just because the Master Record is different. The vendor might have moved.

    ### OUTPUT
    Return the final JSON object.
    """
    
    # ... (Rest of the function remains the same) ...
Step 4: Remove "Hard Overwrite" and Implement "Gap-Filling"

This is the most important logic change. We delete the code that forcefully overwrites data and replace it with logic that only fills empty fields.

Location: repair method (Replace the entire end of the function)

code
Python
download
content_copy
expand_less
def repair(self, parsed_json: dict) -> dict:
        if not self.index: return parsed_json
        
        # 1. Identity Guards (Keep existing)
        parsed_json = self._guard_against_aggregators(parsed_json)
        parsed_json = self._resolve_identities(parsed_json)
        
        # 2. Hybrid Search
        match_metadata, vector_score = self._get_best_valid_match(parsed_json)

        is_valid_match = False
        
        if match_metadata:
            draft_gst = self._clean_value(parsed_json.get("hotel_gst_number"))
            master_gst = self._clean_value(match_metadata.get("hotel_gst_number")) or self._clean_value(match_metadata.get("hotel_gst"))
            
            # A. Diamond Match (Exact GST)
            if draft_gst and master_gst and draft_gst.upper().strip() == master_gst.upper().strip():
                is_valid_match = True
                logger.info(f"💎 Diamond Override: GST {master_gst} confirmed.")
            
            # B. Strong Vector/Hybrid Match
            elif vector_score >= self.FORCE_FIX_THRESHOLD:
                is_valid_match = True
                logger.info(f"✅ Hybrid Match Accepted (Score: {vector_score:.2f})")
            else:
                logger.info(f"❌ Hybrid Match Rejected (Score: {vector_score:.2f})")

        if is_valid_match and match_metadata:
            master = {
                "invoice_hotel_name": self._clean_value(match_metadata.get('invoice_hotel_name') or match_metadata.get('hotel_name')),
                "hotel_gst_number": self._clean_value(match_metadata.get('hotel_gst_number') or match_metadata.get('hotel_gst')),
                "hotel_address": self._clean_value(match_metadata.get('hotel_address')),
                "state_code": self._clean_value(match_metadata.get('state_code'))
            }

            logger.info(f"🔍 RAG Gap-Filling using Master: {master['invoice_hotel_name']}")

            # --- LOGIC FIX: GAP FILLING ONLY ---
            # Instead of blindly overwriting, we prepare a version of the data 
            # where we only fill in MISSING fields from the master.
            
            data_for_llm_review = parsed_json.copy()
            
            for field in self.repair_fields:
                current_val = data_for_llm_review.get(field)
                master_val = master.get(field)
                
                # Check if current value is empty/null/garbage
                is_empty = current_val is None or str(current_val).strip() == ""
                
                if is_empty and master_val:
                    data_for_llm_review[field] = master_val
            
            # Now we ask the LLM to make the final decision based on the 
            # Evidence vs. The Master Record
            repaired_json = self._call_audit_llm(data_for_llm_review, master)
            
            return self._audit_and_fix_math(repaired_json)
        
        return parsed_json
4. How to Verify It's Working

Check the logs:

Previously, you would see: RAG Repairing using Master... followed by the output being overwritten.

Now, you should see: RAG Gap-Filling using Master....

Test Case:

Find an invoice where the Hotel Name is clear (e.g., "Holiday Inn Express") but the address is slightly different from your DB.

Run the pipeline.

Success: The final JSON has the Invoice's address.

Failure: The final JSON has the Database's address.






-----------------prompt for continuing the fix----------------------------------------


"""


Here is a comprehensive, structured prompt you can paste into an AI coding assistant (like ChatGPT, Claude, or Cursor) to implement these changes perfectly.

Copy and Paste the Prompt Below

Subject: Refactor RAG Invoice System to use Multi-Vector Search and Gap-Filling Logic

Context:
I currently have a Python-based Invoice Processing System. The current RAG (Retrieval Augmented Generation) component is causing data integrity issues. It blindly overwrites valid extracted data (OCR) with outdated data from the Vector Database. It also uses a "Soup Search" (mixing Name+Address+GST into one vector), which causes poor retrieval accuracy.

Objective:
I need you to refactor two files: src/scripts/build_rag.py (to create indices) and src/adapters/rag.py (to use them). The goal is to switch to a "Multi-Vector Weighted Search" and a "Gap-Filling" repair strategy.

Part 1: Requirements for src/scripts/build_rag.py

Create/Update this script to generate Two Separate FAISS Indices instead of one.

Input: Load data from master_hotel_db.json.

Logic:

Create name_vector_store.faiss: Contains embeddings of Hotel Names Only.

Create addr_vector_store.faiss: Contains embeddings of Addresses Only.

Create metadata.pkl: The standard list of dicts.

Model: Use sentence-transformers/all-MiniLM-L6-v2.

Output: Save all artifacts to the current directory.

Part 2: Requirements for src/adapters/rag.py

Refactor the RAGRepairAgent class with the following specific changes:

A. Initialization (__init__)

Load both the Name Index and Address Index.

Set a high confidence threshold (0.75 or higher).

Define weights: WEIGHT_NAME = 0.7 and WEIGHT_ADDR = 0.3.

B. "Diamond Match" Logic (Pre-Search)

Before doing any vector search, check the extracted GSTIN against a dictionary of Master GSTINs.

If an exact character match is found, return that candidate immediately (Score: 1.0) and skip vector search.

C. Multi-Vector Weighted Search (_get_best_valid_match)

Do NOT vectorize the GSTIN (it adds noise).

Vectorize the draft_name and search the Name Index.

Vectorize the draft_address and search the Address Index.

Fusion Logic: Combine the scores using the formula: (NameScore * 0.7) + (AddressScore * 0.3).

Validation: If the candidate's State Code does not match the Draft's State Code (and the Draft State is valid), strictly reject the match.

D. "Gap-Filling" Repair Logic (repair)

CRITICAL: Remove the old logic that blindly overwrites fields if the score is high.

Implement Gap-Filling:

Iterate through the repair_fields.

Only inject data from the Master Record into the Draft JSON if the Draft field is None, Empty, or Null.

Exception: If it is a "Diamond Match" (Exact GST match), you are allowed to overwrite the Name and Address to standardize them.

E. The LLM Prompt (_call_audit_llm)

Change the System Prompt to a "Data Reconciliation Agent".

Instruction: Explicitly tell the LLM that the DRAFT INVOICE is the Evidence and the Master Record is just for reference.

Rule: "Do not overwrite valid specific addresses in the Draft with the Master Record, as the vendor may have moved."

Output Format

Please provide the complete code for:

src/scripts/build_rag.py

src/adapters/rag.py

Ensure all imports (faiss, pickle, numpy, etc.) are correct.



"""