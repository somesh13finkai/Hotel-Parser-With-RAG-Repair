import json
import time
import logging
from google import genai
from google.genai import types
from ..interfaces import ILLMClient

logger = logging.getLogger(__name__)

class GeminiAdapter(ILLMClient):
    def __init__(self, api_key: str, model_name="gemini-2.0-flash"):
        self.client = genai.Client(api_key=api_key)
        self.model_name = model_name

    def generate_json(self, prompt: str, content_input) -> dict:
        max_retries = 3
        base_delay = 2 
        
        for attempt in range(max_retries):
            try:
                content_parts = [prompt]
                
                if isinstance(content_input, bytes):
                    doc_part = types.Part.from_bytes(
                        data=content_input,
                        mime_type="application/pdf"
                    )
                    content_parts.append(doc_part)
                else:
                    content_parts.append(f"\n\nDATA CONTEXT:\n{content_input}")
                
                content_parts.append("\n\nReturn valid JSON only.")
                
                response = self.client.models.generate_content(
                    model=self.model_name,
                    contents=content_parts,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.1,
                        # NEW: Force Gemini to read everything
                        safety_settings=[
                            types.SafetySetting(
                                category="HARM_CATEGORY_HATE_SPEECH",
                                threshold="BLOCK_NONE"
                            ),
                            types.SafetySetting(
                                category="HARM_CATEGORY_DANGEROUS_CONTENT",
                                threshold="BLOCK_NONE"
                            ),
                            types.SafetySetting(
                                category="HARM_CATEGORY_SEXUALLY_EXPLICIT",
                                threshold="BLOCK_NONE"
                            ),
                            types.SafetySetting(
                                category="HARM_CATEGORY_HARASSMENT",
                                threshold="BLOCK_NONE"
                            )
                        ]
                    )
                )
                
                if not response.text:
                    raise ValueError("Empty response from Gemini")

                # Clean and Parse
                clean_text = response.text.replace('```json', '').replace('```', '').strip()
                parsed_data = json.loads(clean_text)

                # --- FIX: Handle List vs Dict ---
                if isinstance(parsed_data, list):
                    if len(parsed_data) > 0:
                        return parsed_data[0] # Unwrap the first item
                    else:
                        return {} # Empty list
                
                return parsed_data

            except Exception as e:
                logger.warning(f"⚠️ Gemini Attempt {attempt+1} failed: {e}")
                if attempt < max_retries - 1:
                    time.sleep(base_delay * (2 ** attempt))
                else:
                    logger.error(f"❌ Gemini Failed after {max_retries} retries.")
                    return {}
        
        return {}