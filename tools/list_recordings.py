"""Lists what is stored for each session in the bucket from .env (recordings and logs)."""

import os
from collections import defaultdict

import boto3
from dotenv import load_dotenv

load_dotenv()
s3 = boto3.client(
    "s3",
    endpoint_url=os.environ.get("S3_AGENT_ENDPOINT") or os.environ.get("S3_ENDPOINT") or None,
    aws_access_key_id=os.environ["S3_ACCESS_KEY"],
    aws_secret_access_key=os.environ["S3_SECRET_KEY"],
    region_name=os.environ.get("S3_REGION", "eu-central-1"),
)
by_session = defaultdict(list)
for page in s3.get_paginator("list_objects_v2").paginate(
    Bucket=os.environ["S3_BUCKET"], Prefix=os.environ.get("S3_PREFIX", "sessions")
):
    for o in page.get("Contents", []):
        parts = o["Key"].split("/")
        by_session[parts[1] if len(parts) > 2 else "?"].append((o["Key"], o["Size"]))
for session, objs in sorted(by_session.items()):
    print(session)
    for key, size in objs:
        print(f"  {size:>10}  {key}")
