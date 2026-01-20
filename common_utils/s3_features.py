import os
import mimetypes
import tempfile
import boto3
import logging
from botocore.exceptions import BotoCoreError, ClientError
from urllib.parse import urlparse

# Setup simple logger
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def get_mime_type(file_path):
    mime_type, _ = mimetypes.guess_type(file_path)
    if not mime_type:
        with open(file_path, 'rb') as f:
            header = f.read(2048)
        if header.startswith(b'%PDF'): mime_type = 'application/pdf'
        elif header.startswith(b'\xFF\xD8'): mime_type = 'image/jpeg'
        elif header.startswith(b'\x89PNG'): mime_type = 'image/png'
        else: mime_type = 'application/octet-stream'
    return mime_type

def fetch_file_from_s3(s3_url, return_file_bytes=False, return_mime_type=False, download_dir=None):
    try:
        # Load Creds from Environment (No Config file needed)
        aws_access_key = os.getenv("S3_ACCESS_KEY_ID")
        aws_secret_key = os.getenv("S3_SECRET_ACCESS_KEY")
        
        if not aws_access_key or not aws_secret_key:
            logger.error("❌ Missing S3 Keys in .env file")
            return (None, None, None, None)

        if "s3" not in s3_url:
            s3_url = s3_url.replace("https://finkraftmain.blob.core.windows.net/hotel-invoice-scraped/", "s3://fink-hotel-invoice-scraped/")
        
        s3_url = s3_url.strip()
        if " to /tmp" in s3_url:
            s3_url = s3_url.split(" to /tmp")[0].strip()

        # Initialize Client
        s3_client = boto3.client(
            's3',
            aws_access_key_id=aws_access_key,
            aws_secret_access_key=aws_secret_key,
        )

        # Parse URL
        if s3_url.startswith("s3://"):
            url_parts = s3_url.replace("s3://", "").split("/", 1)
            bucket_name = url_parts[0]
            object_key = url_parts[1]
        else:
            parsed = urlparse(s3_url)
            bucket_name = parsed.netloc.split(".")[0]
            object_key = parsed.path.lstrip("/")

        file_name = os.path.basename(object_key)
        
        # Download
        temp_dir = download_dir or tempfile.gettempdir()
        os.makedirs(temp_dir, exist_ok=True)
        local_file_path = os.path.join(temp_dir, file_name)

        logger.info(f"⬇️ Downloading s3://{bucket_name}/{object_key} ...")
        s3_client.download_file(bucket_name, object_key, local_file_path)

        result = [local_file_path, file_name]

        if return_file_bytes:
            with open(local_file_path, "rb") as f:
                result.append(f.read())
        
        if return_mime_type:
            result.append(get_mime_type(local_file_path))

        return tuple(result)

    except Exception as e:
        logger.error(f"❌ S3 Error: {str(e)}")
        fallback_len = 2 + int(return_file_bytes) + int(return_mime_type)
        return tuple(None for _ in range(fallback_len))