Hotel Invoice Intelligence Engine – Technical Documentation
1. Executive Summary

The Hotel Invoice Intelligence Engine is a specialized, enterprise-grade AI pipeline designed to automate the extraction, validation, and reconciliation of Indian hotel invoices. Unlike generic OCR solutions, this system utilizes a Hybrid Neuro-Symbolic Architecture, combining Multimodal LLMs (Google Gemini Vision) with deterministic code (Regex, Arithmetic) and Retrieval-Augmented Generation (RAG) to ensure GST (Goods and Services Tax) compliance.

The system is engineered to solve "Revenue Leakage" by ensuring Input Tax Credits (ITC) are not lost due to data entry errors, typo-ridden vendor names, or swapped buyer/seller entities.

2. System Architecture

The application follows the Dependency Inversion Principle, decoupling high-level business logic (core.py) from low-level implementation details (database, LLM provider, storage) via strict interfaces (interfaces.py).

High-Level Data Flow

Ingestion (The Scout): Fetches files from S3/Web/Local and normalizes them into text and raw bytes.

Pre-Processing (The Hunter): Scans raw text for specific GST regex patterns to identify the vendor immediately.

Extraction (The Vision): Sends the document image/PDF to Gemini 1.5 Flash with a schema-enforced prompt.

Forensics (The Repair Agent): Validates the extracted data against a Vector Database (FAISS) of known master data. Corrects identities, math, and typos.

Persistence: Saves the clean JSON to MongoDB and updates the "Template Memory" if the extraction was perfect.

3. Module Breakdown
3.1 Core Logic (core.py)

This is the orchestrator. It contains the Pipeline class and the InvoiceData Pydantic model.

Pydantic Schema (InvoiceData):

Strict Typing: Enforces floats for financials and strings for IDs.

clean_currency Validator: Handles messy inputs like Rs. 1,200.00, 1200 INR, or 1200.00 cr by stripping symbols and normalizing to float.

parse_indian_date Validator: Critical for Indian context. Forces dayfirst=True to parse 05/04/2024 as April 5th, not May 4th.

derive_state_from_gst Validator: If the State Code is missing, it extracts the first two digits of the Hotel GSTIN (e.g., 27 from 27AA... represents Maharashtra).

Pipeline Execution (Pipeline.run):

Scout: Downloads file.

Hunter: Tries to find GST regex in raw text. If found, fetches a "Template" (hints from previous successful parses of this vendor).

Extraction: Prompts the LLM.

Repair: Passes the LLM draft to the RAG Agent.

Learning: If no repairs were needed, the structure is saved to TemplateManager.

Flagging: Logic to flag invoices as NEEDS_REVIEW if:

Total Amount is 
≤
0
≤0
.

Identity is missing.

Math check fails (
𝑆
𝑢
𝑏
𝑡
𝑜
𝑡
𝑎
𝑙
+
𝑇
𝑎
𝑥
≠
𝑇
𝑜
𝑡
𝑎
𝑙
Subtotal+Tax

=Total
).

Vendor name contains aggregator keywords (e.g., "MakeMyTrip").

3.2 The Forensic Unit (src/rag.py)

This file (RAGRepairAgent) contains the most complex business logic, designed to "hallucination-proof" the AI.

Vector Search (FAISS):

Maintains two indices: name_vector_store and addr_vector_store.

Bento Box Scoring: A weighted score determines a match:

Name Similarity: 70% weight.

Address Similarity: 30% weight.

Threshold: A composite score 
>
0.75
>0.75
 is required to trust the match.

Diamond Matching:

If the extracted GSTIN exists in the Master Database, the system ignores the Vector Search and locks onto the Master Record.

Why? GSTIN is a unique identifier. If the OCR reads the GST correctly, the Name and Address in the database are treated as the "Single Source of Truth," overriding OCR errors.

Aggregator Guard (_guard_against_aggregators):

Detects if the vendor name is an OTA (Online Travel Agent) like "Cleartrip" or "Goibibo".

The Swap Fix: If an OTA is detected, it checks the Buyer field. If the Buyer field contains a valid Hotel GST, the system infers that the AI swapped the Seller and Buyer, and corrects them.

Math Audit (_audit_and_fix_math):

Re-calculates Subtotal + Tax. If the result differs from the Total by more than 1.5 units (rounding buffer), it flags the record for review or attempts to fix the Total.

LLM Repair (_call_audit_llm):

If a match is found, a second, smaller LLM call is made. It takes the Draft JSON and the Master Record and merges them. This ensures the output format remains consistent while injecting the correct master data.

3.3 Connectivity Adapters

LLM Client (src/llm.py):

Wraps Google GenAI SDK.

Safety Settings: Explicitly sets safety thresholds to BLOCK_NONE. This is crucial for invoices that might contain items (like alcohol or chemicals) that generic safety filters might flag.

Retries: Implements exponential backoff for API stability.

Database (src/database.py):

Manages MongoDB connections using certifi for SSL verification.

Separates the hsn_breakup into a nested object for cleaner querying in the future.

Storage & OCR (src/storage.py):

Hybrid Extraction:

Tries pdfplumber (fast, digital PDFs).

If text count is low, falls back to pytesseract (OCR for scanned images).

Also returns raw file_bytes for the LLM's vision capabilities.

Supports S3, HTTP, and Local file paths seamlessly.

4. Key Algorithms & Logic
The "Hunter" (Regex GST Validation)

Located in core.py and rag.py.

code
Python
download
content_copy
expand_less
GST_REGEX = r"\b\d{2}[A-Z]{5}\d{4}[A-Z]{1}[A-Z\d]{1}[Z]{1}[A-Z\d]{1}\b"

The system doesn't rely solely on the LLM to read the GSTIN. It scans the raw text first. If a match is found, it validates the checksum logic (to an extent) or checks the DB. This prevents "O" vs "0" (Letter O vs Zero) hallucinations.

The Learning Loop (src/templates.py)

If the system parses an invoice and the repair_audit is empty (meaning the LLM got it 100% right on the first try and passed all math/identity checks), the system saves a "Template" for that Vendor GST.

Future Optimization: When this vendor is seen again, the prompt can be injected with specific instructions (e.g., "This vendor puts the Invoice Number in the top left").

5. Data Dictionary (Output Schema)
Field	Type	Description
invoice_hotel_name	String	Legal Name of the Vendor (e.g., "Barque Hotels Pvt Ltd").
hotel_gst_number	String	15-char GSTIN of the Seller.
buyer_gst_number	String	15-char GSTIN of the entity being billed.
total_amount	Float	Grand Total (Invoice Value).
tax_amount	Float	Total Tax (IGST + CGST + SGST).
hsn_996311_amount	Float	Room Rent (Crucial for ITC eligibility).
hsn_996332_amount	Float	Food & Beverage (Often blocked for ITC).
parser_status	String	PARSED, NEEDS_REVIEW, or AI_PARSER_FAILED.
6. Deployment & Configuration
Prerequisites

System Libraries: tesseract-ocr, poppler-utils (for PDF processing).

Python: 3.10+

Vector Store: Requires pre-built vector_store.faiss and metadata.pkl generated from the Master Data CSV.

Environment Variables (.env)
code
Ini
download
content_copy
expand_less
MONGO_URI=mongodb+srv://...
GEMINI_API_KEY=AIzaSy...
S3_ACCESS_KEY_ID=...
S3_SECRET_ACCESS_KEY=...
Running the Pipeline

The entry point is Pipeline.run(invoice_record). The invoice_record must contain:

_id: A unique Mongo ID.

attachment_url: S3 link or file path.

7. Future Roadmap & Improvements

Based on the current codebase, the following improvements are logical next steps:

HSN Logic Refinement: Currently, HSN codes (e.g., 996311) are hardcoded in the Pydantic model. Moving this to a dynamic configuration or database collection would allow easier updates as tax laws change.

Async Processing: The current core.py runs synchronously. Wrapping the Pipeline.run in a Celery task would allow parallel processing of thousands of invoices.

Feedback Loop UI: A frontend interface where accountants can manually correct NEEDS_REVIEW items. These manual corrections should ideally update the Vector Database to improve the RAG agent's accuracy over time.

Advanced Image Pre-processing: Integrating OpenCV to de-skew or de-noise scanned receipts before sending them to the LLM could improve OCR accuracy on low-quality mobile scans.