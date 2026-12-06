"""S3-compatible object storage (Cloudflare R2) for StoredFile bytes.

Keys are ``<prefix>/<uuid>`` where prefix is the tenant schema in SaaS mode
(``t_<slug>``) or ``selfhosted`` — so closing a store can delete its whole
prefix without touching anyone else's files.
"""

import uuid

from flask import current_app, g, has_app_context

_client_cache = {}


def is_enabled():
    return has_app_context() and bool(current_app.config.get("OBJECT_STORAGE_BUCKET"))


def _bucket():
    return current_app.config["OBJECT_STORAGE_BUCKET"]


def _client():
    cfg = current_app.config
    cache_key = (cfg["OBJECT_STORAGE_ENDPOINT_URL"], cfg["OBJECT_STORAGE_ACCESS_KEY_ID"])
    client = _client_cache.get(cache_key)
    if client is None:
        import boto3
        from botocore.config import Config

        client = boto3.client(
            "s3",
            endpoint_url=cfg["OBJECT_STORAGE_ENDPOINT_URL"] or None,
            aws_access_key_id=cfg["OBJECT_STORAGE_ACCESS_KEY_ID"],
            aws_secret_access_key=cfg["OBJECT_STORAGE_SECRET_ACCESS_KEY"],
            region_name=cfg.get("OBJECT_STORAGE_REGION") or "auto",
            config=Config(
                signature_version="s3v4",
                retries={"max_attempts": 3, "mode": "standard"},
                # boto3 >= 1.36 adds CRC checksums by default; only send them
                # when an operation requires it, for S3-compatible stores.
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )
        _client_cache[cache_key] = client
    return client


def key_prefix():
    return getattr(g, "tenant_schema", None) or "selfhosted"


def new_key():
    return f"{key_prefix()}/{uuid.uuid4().hex}"


def put(key, data, content_type):
    _client().put_object(Bucket=_bucket(), Key=key, Body=data, ContentType=content_type)


def get(key):
    return _client().get_object(Bucket=_bucket(), Key=key)["Body"].read()


def delete_keys(keys):
    keys = [k for k in keys if k]
    client = _client()
    # DeleteObjects takes at most 1000 keys per call.
    for start in range(0, len(keys), 1000):
        batch = keys[start : start + 1000]
        client.delete_objects(
            Bucket=_bucket(),
            Delete={"Objects": [{"Key": k} for k in batch], "Quiet": True},
        )


def delete_prefix(prefix):
    """Delete every object under ``prefix/`` (store closure)."""
    client = _client()
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=_bucket(), Prefix=f"{prefix.rstrip('/')}/"):
        delete_keys([obj["Key"] for obj in page.get("Contents", [])])
