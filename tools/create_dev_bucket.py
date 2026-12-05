"""Creates the recordings bucket in the local SeaweedFS (infra/dev). Dev only."""

import boto3

s3 = boto3.client(
    "s3",
    endpoint_url="http://localhost:8333",
    aws_access_key_id="devaccess",
    aws_secret_access_key="devsecret",
    region_name="eu-central-1",
)
s3.create_bucket(Bucket="nego-recordings")
print("created bucket nego-recordings")
