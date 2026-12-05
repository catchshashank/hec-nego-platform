"""Uploads call-log files to the same EU bucket as the recordings."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from .config import StorageConfig

logger = logging.getLogger("nego-agent.storage")


def _client(cfg: StorageConfig):
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        region_name=cfg.region,
        endpoint_url=cfg.agent_endpoint or cfg.endpoint or None,
        aws_access_key_id=cfg.access_key,
        aws_secret_access_key=cfg.secret_key,
        config=Config(s3={"addressing_style": "path" if cfg.force_path_style else "auto"}),
    )


def _upload(cfg: StorageConfig, files: dict[str, Path]) -> list[str]:
    client = _client(cfg)
    # On AWS ask for server-side encryption explicitly; other S3-compatible stores
    # (Scaleway, OVH, MinIO, ...) encrypt by bucket policy and may reject the header.
    extra = {"ServerSideEncryption": "AES256"} if not cfg.endpoint else {}
    done = []
    for key, path in files.items():
        client.upload_file(str(path), cfg.bucket, key, ExtraArgs=extra)
        done.append(key)
    return done


async def upload_files(cfg: StorageConfig, files: dict[str, Path]) -> list[str]:
    """files maps object key -> local path. Runs in a thread so the event loop stays free."""
    return await asyncio.to_thread(_upload, cfg, files)
