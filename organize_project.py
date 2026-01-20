import os
import shutil

# --- CONFIGURATION ---
# The new folder name
TARGET_FOLDER = "dev_tools"

# List of files to move (based on your screenshot)
FILES_TO_MOVE = [
    "add_manual_records.py",
    "check_models.py",
    "convert_senior_csv.py",
    "create_golden_master.py",
    "debug_specific.py",
    "filter_ground_truth.py",
    "generate_draft_csv.py",
    "grade_results.py",
    "ingest.py",  # This is a setup script, fits better in tools
    "inspect_and_download.py",
    "prepare_test_set.py",
    "process_csv_files.py",
    "run_audit.py",
    "run_test_batch.py",
    "tests.py",
    "verify_chaos_made.py", # Matches your screenshot typo
    "verify_safety.py",
    "view_results.py"
]

# The magic code to fix imports
IMPORT_FIX = """import sys
import os
# Add the parent directory to sys.path to allow imports from 'src'
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

"""

def organize():
    # 1. Create Directory
    if not os.path.exists(TARGET_FOLDER):
        os.makedirs(TARGET_FOLDER)
        print(f"📁 Created folder: {TARGET_FOLDER}/")

    moved_count = 0

    # 2. Process Files
    for filename in FILES_TO_MOVE:
        if os.path.exists(filename):
            try:
                # Read original content
                with open(filename, 'r', encoding='utf-8') as f:
                    content = f.readlines()

                # Check if we need to inject the fix (avoid double injection)
                if "sys.path.append" not in "".join(content[:10]):
                    # Inject fix at the top
                    new_content = [IMPORT_FIX] + content
                else:
                    new_content = content

                # Define new path
                new_path = os.path.join(TARGET_FOLDER, filename)

                # Write to new location
                with open(new_path, 'w', encoding='utf-8') as f:
                    f.writelines(new_content)

                # Delete old file
                os.remove(filename)
                
                print(f"✅ Moved & Fixed: {filename}")
                moved_count += 1

            except Exception as e:
                print(f"❌ Error moving {filename}: {e}")
        else:
            print(f"⚠️  Skipped (Not found): {filename}")

    print("-" * 40)
    print(f"🎉 Done! Moved {moved_count} files to '{TARGET_FOLDER}/'.")
    print(f"👉 You can now run them like: python3 {TARGET_FOLDER}/debug_specific.py")

if __name__ == "__main__":
    organize()