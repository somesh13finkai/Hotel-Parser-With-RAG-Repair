# 🕵️ Scout & Switch Pipeline (POC)

## 1. The Core Concept
This project is a modular document processing pipeline designed to be **"Plug-and-Play"**. 
We follow **SOLID** principles so we can swap out expensive tools (like GPT-4 or AWS Textract) for cheaper ones (like Tesseract or Gemini) without breaking the app.

## 2. Architecture Mapping (Diagram vs. Code)
Open the `scout_and_switch_pipeline.mmd` diagram. Here is how the code implements those 5 phases:

| [cite_start]Diagram Phase  | Concept | Where in Code? |
| :--- | :--- | :--- |
| **Phase 1: Identification** | Check file type (PDF/Img) & find GSTIN | `src/core.py` -> `phase_1_scout()` <br> `src/adapters.py` -> `LocalScout` |
| **Phase 2: Routing** | Check DB for existing template or use Fallback | `src/core.py` -> `phase_2_router()` <br> `src/adapters.py` -> `MongoAdapter` |
| **Phase 3: Extraction** | Send to LLM (Gemini) to get JSON | `src/core.py` -> `phase_3_4_extract_validate()` <br> `src/adapters.py` -> `GeminiAdapter` |
| **Phase 4: Validation** | Self-Correction Loop | `src/core.py` -> `phase_3_4_extract_validate()` (Retry Logic) |
| **Phase 5: Learning** | Save data & auto-generate new schemas | `src/core.py` -> `phase_5_learning()` |

## 3. How to "Switch" Tools (The Strategy Pattern)
This is the most important part of the codebase. We use **Interfaces** (Contracts) to define *what* a tool should do, not *how*.

* **The Rules (`src/interfaces.py`):** Defines that every Scout *must* have an `extract_text()` method.
* **The Tools (`src/adapters.py`):** Where the actual code lives (Tesseract, Gemini, Mongo).
* **The Logic (`src/core.py`):** The manager that gives orders. It doesn't care *which* tool is used, as long as it follows the rules.

**Scenario:** *We want to switch from MongoDB to PostgreSQL.*
1.  Create a `PostgresAdapter` in `adapters.py`.
2.  Make sure it inherits from `IDatabase`.
3.  Change **1 line** in `main.py` to use `PostgresAdapter` instead of `MongoAdapter`.

## 4. Setup Guide for New Devs

### Prerequisites
1.  **System Tools:**
    * Install **Tesseract OCR** (Required for Phase 1).
        * *Mac:* `brew install tesseract`
        * *Windows:* Download Installer & add to PATH.
        * *Linux:* `sudo apt-get install tesseract-ocr`
    * Install **Docker** (For the Database).

2.  **Database:**
    Run this command to start a local MongoDB:
    ```bash
    docker run -d -p 27017:27017 --name scout-mongo mongo:latest
    ```

3.  **Environment Variables:**
    Create a `.env` file in the root:
    ```ini
    MONGO_URI=mongodb://localhost:27017/
    GEMINI_API_KEY=your_key_here
    ```

4.  **Dependencies:**
    ```bash
    pip install -r requirements.txt
    ```

### How to Run
```bash
python main.py