import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import unittest
from unittest.mock import MagicMock, patch
import json

# Import your actual code
# (Assuming your folder structure is src/core.py and src/adapters.py)
from src.core import InvoiceData, Pipeline
from src.adapters import RAGRepairAgent, TemplateManager

class TestInvoiceSchema(unittest.TestCase):
    """
    Tests the Pydantic Schema (The Gatekeeper).
    Ensures data types are cleaned before saving.
    """
    def test_currency_cleaning(self):
        # Scenario: OCR returns messy currency strings
        raw_data = {
            "total_amount": "Rs. 1,200.50",
            "tax_amount": "$ 500",
            "state_code": "06"
        }
        invoice = InvoiceData(**raw_data)
        
        # Expectation: Clean floats
        self.assertEqual(invoice.total_amount, 1200.50)
        self.assertEqual(invoice.tax_amount, 500.0)

    def test_state_code_fix(self):
        # Scenario: OCR returns integer 36 instead of string "36"
        # This caused your crash earlier.
        raw_data = {
            "state_code": 36, 
            "total_amount": 100
        }
        invoice = InvoiceData(**raw_data)
        
        # Expectation: Converted to string
        self.assertEqual(invoice.state_code, "36")
        self.assertIsInstance(invoice.state_code, str)

class TestRAGLogic(unittest.TestCase):
    """
    Tests the 'Brain' logic (Math, Swaps, GST Cleaning).
    We mock the heavy resources (FAISS/Pickle) so tests run instantly.
    """
    
    def setUp(self):
        # Bypass loading the heavy FAISS/Pickle files
        with patch.object(RAGRepairAgent, '_load_resources'):
            self.agent = RAGRepairAgent("dummy.faiss", "dummy.pkl", "dummy-model", "dummy-key")
            
            # Manually inject a fake "Phone Book" (Master Data)
            self.agent.gst_index = {
                "36AADCB4211A1ZI": {
                    "hotel_name": "Holiday Inn Hitec City",
                    "hotel_gst": "36AADCB4211A1ZI"
                }
            }

    def test_gst_typo_cleaning(self):
        # Scenario: OCR reads 'O' instead of '0'
        bad_gst = "O6AACCC4602P2ZM"
        cleaned = self.agent._clean_value(bad_gst)
        self.assertEqual(cleaned, "06AACCC4602P2ZM")

    def test_identity_swap_resolution(self):
        # Scenario: LLM swaps Buyer and Seller
        # 36AAD... is in our fake phone book (Hotel)
        # 06AAB... is NOT (Buyer)
        
        swapped_json = {
            "hotel_gst_number": "06AABCE7582R1ZX", # Actually Buyer
            "buyer_gst_number": "36AADCB4211A1ZI"  # Actually Hotel
        }
        
        fixed_json = self.agent._resolve_identities(swapped_json)
        
        # Expectation: They should be swapped back
        self.assertEqual(fixed_json["hotel_gst_number"], "36AADCB4211A1ZI")
        self.assertEqual(fixed_json["buyer_gst_number"], "06AABCE7582R1ZX")

    def test_math_sanity_check_mixed_rates(self):
        # Scenario: Mixed Tax Rates (Blooms Cochin Case)
        # Subtotal + Tax = Total exactly.
        # Extracted Rate says 12%, but math implies ~11%.
        # System should TRUST the OCR, not force 12%.
        
        data = {
            "subtotal_amount": 8945.07,
            "tax_amount": 986.72,
            "total_amount": 9931.79, # This matches sum exactly
            "gst_rate": 12
        }
        
        result = self.agent._audit_and_fix_math(data)
        
        # Expectation: Total should NOT change to (8945 * 1.12)
        self.assertEqual(float(result["total_amount"]), 9931.79)

    def test_math_repair_missing_total(self):
        # Scenario: OCR missed the total
        data = {
            "subtotal_amount": 1000,
            "tax_amount": 180,
            "total_amount": 0
        }
        
        result = self.agent._audit_and_fix_math(data)
        
        # Expectation: 1000 + 180 = 1180
        self.assertEqual(float(result["total_amount"]), 1180.0)

class TestPipelineIntegration(unittest.TestCase):
    """
    Tests the flow without calling real APIs.
    """
    def setUp(self):
        self.mock_db = MagicMock()
        self.mock_scout = MagicMock()
        self.mock_llm = MagicMock()
        self.mock_rag = MagicMock()
        
        # Initialize Pipeline with mocks
        self.pipeline = Pipeline(self.mock_db, self.mock_scout, self.mock_llm, self.mock_rag)
        
        # Mock the Template Manager inside pipeline
        self.pipeline.template_manager = MagicMock()
        self.pipeline.template_manager.get_template.return_value = None

    def test_pipeline_run_success(self):
        # 1. Setup Mock Returns
        self.mock_scout.extract_text.return_value = ("Raw Text GST: 06AA...", b"fake_image_bytes")
        
        self.mock_llm.generate_json.return_value = {
            "invoice_hotel_name": "Test Hotel",
            "total_amount": 1000
        }
        
        self.mock_rag.repair.return_value = {
            "invoice_hotel_name": "Test Hotel Repaired",
            "total_amount": 1000
        }

        # 2. Run Pipeline
        record = {"_id": "test_doc.pdf", "attachment_url": "s3://bucket/file.pdf"}
        self.pipeline.run(record)

        # 3. Assertions (Did it do what it was supposed to?)
        
        # Did it call the Scout?
        self.mock_scout.extract_text.assert_called_once()
        
        # Did it call Gemini with Bytes?
        self.mock_llm.generate_json.assert_called_once()
        args, _ = self.mock_llm.generate_json.call_args
        self.assertEqual(args[1], b"fake_image_bytes") # Ensure bytes were passed
        
        # Did it save to DB?
        self.mock_db.save_invoice.assert_called_once()
        
        # Check if Audit Log was generated
        save_call_args = self.mock_db.save_invoice.call_args[0][0]
        self.assertIn("repair_audit", save_call_args)
        self.assertEqual(save_call_args["repair_audit"]["invoice_hotel_name"]["original_ocr"], "Test Hotel")

if __name__ == '__main__':
    unittest.main()