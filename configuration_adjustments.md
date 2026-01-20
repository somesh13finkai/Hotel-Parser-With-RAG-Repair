🔧 Repair System Configuration Guide
1. How to Change Which Fields Get Repaired
By default, the system only forces repairs on invoice_hotel_name, hotel_gst_number, etc. You can add or remove fields (e.g., if you want to trust the AI for dates but force the address from Master Data).
File: main.py
Variable: FIELDS_TO_REPAIR
Example:
code
Python
# In main.py

FIELDS_TO_REPAIR = [
    "invoice_hotel_name",  # Fix names (e.g. "Treebo" -> "Treebo Trend")
    "hotel_gst_number",    # Fix typos in GST
    "hotel_address",       # Force address to match Master Record
    "state_code",          # Force state code match
    # "invoice_date"       # <--- Uncomment to force Date from Master 
]
2. Adjust Sensitivity (Thresholds)
You can control how "confident" the system needs to be before it overwrites the OCR data.
File: src/adapters.py
Class: RAGRepairAgent (inside __init__ method)
The 4 Control Knobs:
Variable	Value (Current)	Description	Action
VECTOR_HIGH_CONFIDENCE	0.85	If Vector Score is above this, trust the match immediately (even if names look slightly different).	Lower to 0.80 to repair more.<br>Raise to 0.90 to reduce false positives.
VECTOR_MID_CONFIDENCE	0.60	If Vector Score is okay (but not great), we check the Fuzzy Name Match (Levenshtein distance).	Lower to 0.50 to allow weaker vector matches to be rescued by name similarity.
FUZZY_NAME_MATCH_THRESHOLD	85 (out of 100)	How similar must the spellings be to "Rescue" a mid-confidence vector match? (e.g., "Hilton" vs "Hiltn").	Lower to 70 to catch bad OCR typos.<br>Raise to 90 if distinct hotels are getting mixed up.
FORCE_FIX_THRESHOLD	0.90	If the score is this high, Python will Force Overwrite the values, ignoring what the LLM says.	Lower to 0.85 if the LLM is refusing to fix obvious errors.
Code Location:
code
Python
# src/adapters.py

class RAGRepairAgent(IRepairAgent):
    def __init__(self, ...):
        # ...
        self.VECTOR_HIGH_CONFIDENCE = 0.85
        self.VECTOR_MID_CONFIDENCE = 0.60
        self.FUZZY_NAME_MATCH_THRESHOLD = 85 
        self.FORCE_FIX_THRESHOLD = 0.90
3. How to Update Master Data (The Phone Book)
If the agent isn't repairing a specific hotel, it's likely because that hotel isn't in your "Phone Book" (Vector DB).
Open File: invoices.csv (in root directory).
Add Row: Add the clean, correct details.
code
Csv
invoice_hotel_name,hotel_gst_number,hotel_address,state_code
New Hotel Name,29AAAAA0000A1Z5,123 New Road Bangalore,29
Run Ingest: You must run this command for changes to take effect.
code
Bash
python3 ingest.py
4. Advanced: The "Diamond Override" Logic
There is a special hard-coded rule in src/adapters.py called the Diamond Override.
Logic: If the hotel_gst_number extracted from the PDF exactly matches a GST in your invoices.csv, the system ignores all thresholds and name mismatches. It trusts the Master Data 100%.
Why change it? You typically shouldn't. But if you have reused GSTs for different branches and need to rely on Name instead of GST, you would disable this.
To Disable/Modify (Advanced):
File: src/adapters.py
Method: repair
code
Python
# Comment out this block to disable strict GST trust
if draft_gst and master_gst and draft_gst == master_gst:
    is_valid_match = True
    is_diamond_override = True
5. Summary of Tuning Scenarios
Scenario	Solution
"It's not repairing obvious typos."	Lower FUZZY_NAME_MATCH_THRESHOLD to 70 in adapters.py.
"It's repairing hotels that are actually different (e.g. Novotel vs Ibis)."	Raise VECTOR_HIGH_CONFIDENCE to 0.90 and FUZZY_NAME_MATCH_THRESHOLD to 90.
"It knows the GST but keeps the wrong name."	Ensure the GST is in invoices.csv and run python3 ingest.py. The Diamond Override will handle it.
"I want it to repair the Date too."	Add "invoice_date" to FIELDS_TO_REPAIR in main.py.
