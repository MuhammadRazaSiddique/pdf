import os
import boto3
from botocore.client import Config

S3_ENDPOINT_URL = os.getenv("S3_ENDPOINT_URL")
S3_ACCESS_KEY = os.getenv("S3_ACCESS_KEY")
S3_SECRET_KEY = os.getenv("S3_SECRET_KEY")
S3_BUCKET = os.getenv("S3_BUCKET")
S3_REGION = os.getenv("S3_REGION", "us-east-1")

def s3_client():
    return boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT_URL,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name=S3_REGION,
        config=Config(signature_version="s3v4"),
    )

def ensure_bucket():
    c = s3_client()
    buckets = [b["Name"] for b in c.list_buckets().get("Buckets", [])]
    if S3_BUCKET not in buckets:
        c.create_bucket(Bucket=S3_BUCKET)

def put_object(key: str, data: bytes, content_type: str):
    c = s3_client()
    c.put_object(Bucket=S3_BUCKET, Key=key, Body=data, ContentType=content_type)

def get_object_bytes(key: str) -> bytes:
    c = s3_client()
    obj = c.get_object(Bucket=S3_BUCKET, Key=key)
    return obj["Body"].read()