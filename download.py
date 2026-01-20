import os
import boto3
from urllib.parse import urlparse, unquote
from dotenv import load_dotenv

# 1. Load credentials from .env
load_dotenv()

# --- UPDATE: Using the specific keys from your screenshot ---
AWS_ACCESS_KEY = os.getenv("S3_ACCESS_KEY_ID")       
AWS_SECRET_KEY = os.getenv("S3_SECRET_ACCESS_KEY")   
AWS_REGION = os.getenv("AWS_REGION", "ap-south-1")   # Defaults to Mumbai if not in .env

# 2. Setup S3 Client with these credentials
s3_client = boto3.client(
    's3',
    aws_access_key_id=AWS_ACCESS_KEY,
    aws_secret_access_key=AWS_SECRET_KEY,
    region_name=AWS_REGION
)

INPUT_FILE = "invoice_links.txt"
DOWNLOAD_DIR = "data"

def download_all():
    # Create folder if it doesn't exist
    if not os.path.exists(DOWNLOAD_DIR):
        os.makedirs(DOWNLOAD_DIR)

    # Check if links file exists
    if not os.path.exists(INPUT_FILE):
        print(f"❌ Error: '{INPUT_FILE}' not found.")
        return

    print(f"📂 Reading links from {INPUT_FILE}...")
    
    with open(INPUT_FILE, 'r') as f:
        # Filter out empty lines
        urls = [line.strip() for line in f if line.strip()]

    print(f"🚀 Found {len(urls)} files. Starting download...\n")

    success_count = 0
    
    for i, url in enumerate(urls):
        try:
            # --- Parse URL to extract Bucket Name and Key ---
            # URL Format: https://bucket-name.s3.region.amazonaws.com/folder/file.pdf
            parsed = urlparse(url)
            
            # 1. Extract Bucket Name
            # The URL structure usually puts the bucket name first in the hostname
            host_parts = parsed.netloc.split('.')
            bucket_name = host_parts[0]
            
            # 2. Extract Key (path to the file inside the bucket)
            # unquote() handles spaces (%20) or special characters
            object_key = unquote(parsed.path.lstrip('/'))
            
            # 3. Create Local Filename
            filename = os.path.basename(object_key)
            local_path = os.path.join(DOWNLOAD_DIR, filename)

            # Skip if file already exists locally
            if os.path.exists(local_path):
                print(f"[{i+1}/{len(urls)}] ⏭️  Skipping (exists): {filename}")
                continue

            # --- Download using the loaded credentials ---
            print(f"[{i+1}/{len(urls)}] ⬇️  Downloading: {filename}")
            s3_client.download_file(bucket_name, object_key, local_path)
            success_count += 1

        except Exception as e:
            print(f"❌ Failed to download file {i+1}")
            print(f"   Link: {url}")
            print(f"   Error: {e}")

    print(f"\n✅ Completed! {success_count} new files downloaded to '{DOWNLOAD_DIR}/'.")

if __name__ == "__main__":
    download_all()