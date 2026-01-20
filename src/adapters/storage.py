import os
import requests
import logging
import pdfplumber
import pytesseract
from PIL import Image  
from io import BytesIO
from ..interfaces import IScout

# Optional: Import pdf2image
try:
    from pdf2image import convert_from_bytes
except ImportError:
    convert_from_bytes = None

logger = logging.getLogger(__name__)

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