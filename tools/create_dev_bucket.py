"""Creates the recordings bucket in the local MinIO from infra/docker-compose.yml. Dev only.

  python tools/create_dev_bucket.py            # bucket nego-audio on http://localhost:9000
"""

import os

import boto3

s3 = boto3.client(
    "s3",
    endpoint_url=os.environ.get("S3_ENDPOINT", "http://localhost:9000"),
    aws_access_key_id=os.environ.get("S3_ACCESS_KEY", "minio"),
    aws_secret_access_key=os.environ.get("S3_SECRET_KEY", "minio-secret"),
    region_name=os.environ.get("S3_REGION", "eu-central-1"),
)
bucket = os.environ.get("S3_BUCKET", "nego-audio")
s3.create_bucket(Bucket=bucket)
print(f"created bucket {bucket}")
