import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import google.generativeai as genai
import os
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")
if not api_key:
    print("❌ Error: GEMINI_API_KEY is missing from .env")
    exit()

genai.configure(api_key=api_key)

print("Checking available models for your API key...")
try:
    count = 0
    for m in genai.list_models():
        if 'generateContent' in m.supported_generation_methods:
            print(f"✅ FOUND: {m.name}")
            count += 1

    if count == 0:
        print("⚠️ No models found! Check if 'Generative AI API' is enabled in your Google Cloud Console.")

except Exception as e:
    print(f"❌ Connection Failed: {e}")