"""
S3 helper for closet images.

Images are private. The app never stores full URLs in MongoDB - it stores the
object key (image_ref), e.g. "closet/user_123/item_456.jpg", and asks this
module for short-lived presigned URLs when it needs to upload or show a photo.

Two prefixes:
  closet/{user_id}/{itm_...}.{ext}   closet photos, kept until the user deletes the item
  found/{user_id}/{fnd_...}.{ext}    photos of items the user found (FR-08); an S3 lifecycle
                                     rule deletes them after 31 days (setup/s3/)
"""
import os
import re

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError
from dotenv import load_dotenv

from helper.logger import get_logger

load_dotenv()
logger = get_logger(__name__)

AWS_REGION = os.getenv("AWS_REGION", "eu-north-1")
S3_BUCKET_NAME = os.getenv("S3_BUCKET_NAME", "threadline-closet-images-dev")
UPLOAD_URL_EXPIRES = int(os.getenv("S3_UPLOAD_URL_EXPIRES", 300))   # 5 min
VIEW_URL_EXPIRES = int(os.getenv("S3_VIEW_URL_EXPIRES", 3600))      # 1 hour

# content type -> file extension
ALLOWED_CONTENT_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/heic": "heic",
}

_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_s3_client = None


def get_s3_client():
    """Return a shared boto3 S3 client (credentials come from AWS_* env vars)."""
    global _s3_client
    if _s3_client is None:
        _s3_client = boto3.client(
            "s3",
            region_name=AWS_REGION,
            config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
        )
    return _s3_client


# ---------------------------------------------------------------------------
# Keys
# ---------------------------------------------------------------------------
CLOSET_PREFIX = "closet"
FOUND_PREFIX = "found"
_PREFIXES = (CLOSET_PREFIX, FOUND_PREFIX)


def build_image_key(user_id: str, item_id: str, content_type: str, prefix: str = CLOSET_PREFIX) -> str:
    """{prefix}/{user_id}/{item_id}.{ext} - this is what goes in image_ref."""
    if prefix not in _PREFIXES:
        raise ValueError(f"Invalid prefix: {prefix!r}")
    for label, value in (("user_id", user_id), ("item_id", item_id)):
        if not _ID_PATTERN.match(value or ""):
            raise ValueError(f"Invalid {label}: {value!r}")
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise ValueError(f"Unsupported image type: {content_type}")
    return f"{prefix}/{user_id}/{item_id}.{ALLOWED_CONTENT_TYPES[content_type]}"


def build_found_key(user_id: str, found_item_id: str, content_type: str) -> str:
    """found/{user_id}/{found_item_id}.{ext}: expires through the bucket's lifecycle rule."""
    return build_image_key(user_id, found_item_id, content_type, prefix=FOUND_PREFIX)


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------
def upload_image(data: bytes, key: str, content_type: str) -> str:
    """Upload image bytes from the backend. Returns the key."""
    get_s3_client().put_object(
        Bucket=S3_BUCKET_NAME, Key=key, Body=data, ContentType=content_type
    )
    logger.info(f"Uploaded s3://{S3_BUCKET_NAME}/{key}")
    return key


def get_upload_url(key: str, content_type: str, expires: int = UPLOAD_URL_EXPIRES) -> str:
    """
    Presigned PUT URL so the app can upload straight to S3.
    The client must send the same Content-Type header it was signed with.
    """
    return get_s3_client().generate_presigned_url(
        "put_object",
        Params={"Bucket": S3_BUCKET_NAME, "Key": key, "ContentType": content_type},
        ExpiresIn=expires,
    )


# ---------------------------------------------------------------------------
# Read
# ---------------------------------------------------------------------------
def get_view_url(key: str, expires: int = VIEW_URL_EXPIRES) -> str:
    """Presigned GET URL for showing an image in the app."""
    return get_s3_client().generate_presigned_url(
        "get_object",
        Params={"Bucket": S3_BUCKET_NAME, "Key": key},
        ExpiresIn=expires,
    )


def download_image(key: str) -> bytes:
    """Fetch image bytes (e.g. to send to the vision model)."""
    response = get_s3_client().get_object(Bucket=S3_BUCKET_NAME, Key=key)
    return response["Body"].read()


def image_exists(key: str) -> bool:
    """True if the object exists (used to confirm a presigned upload finished)."""
    try:
        get_s3_client().head_object(Bucket=S3_BUCKET_NAME, Key=key)
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return False
        raise


# ---------------------------------------------------------------------------
# Delete
# ---------------------------------------------------------------------------
def delete_image(key: str) -> None:
    get_s3_client().delete_object(Bucket=S3_BUCKET_NAME, Key=key)
    logger.info(f"Deleted s3://{S3_BUCKET_NAME}/{key}")


def copy_image(src_key: str, dst_key: str) -> str:
    """Server-side copy inside the bucket (e.g. a found photo saved to the closet). Returns dst_key."""
    get_s3_client().copy_object(Bucket=S3_BUCKET_NAME, Key=dst_key,
                                CopySource={"Bucket": S3_BUCKET_NAME, "Key": src_key})
    logger.info(f"Copied s3://{S3_BUCKET_NAME}/{src_key} -> {dst_key}")
    return dst_key


def delete_user_images(user_id: str) -> int:
    """Delete every image under closet/{user_id}/ and found/{user_id}/ (account deletion). Returns count."""
    if not _ID_PATTERN.match(user_id or ""):
        raise ValueError(f"Invalid user_id: {user_id!r}")
    client = get_s3_client()
    paginator = client.get_paginator("list_objects_v2")
    deleted = 0
    for prefix in _PREFIXES:
        for page in paginator.paginate(Bucket=S3_BUCKET_NAME, Prefix=f"{prefix}/{user_id}/"):
            objects = [{"Key": obj["Key"]} for obj in page.get("Contents", [])]
            if objects:
                client.delete_objects(Bucket=S3_BUCKET_NAME, Delete={"Objects": objects})
                deleted += len(objects)
    logger.info(f"Deleted {deleted} image(s) for user {user_id}")
    return deleted


def list_images(prefix: str = CLOSET_PREFIX):
    """Yield (key, last_modified) for every object under {prefix}/ (all users)."""
    if prefix not in _PREFIXES:
        raise ValueError(f"Invalid prefix: {prefix!r}")
    paginator = get_s3_client().get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=S3_BUCKET_NAME, Prefix=f"{prefix}/"):
        for obj in page.get("Contents", []):
            yield obj["Key"], obj["LastModified"]


def image_ref_belongs_to(image_ref: str, user_id: str, item_id: str, prefix: str = CLOSET_PREFIX) -> bool:
    """True if image_ref is exactly {prefix}/{user_id}/{item_id}.{allowed ext}."""
    base, _, ext = (image_ref or "").rpartition(".")
    return base == f"{prefix}/{user_id}/{item_id}" and ext in ALLOWED_CONTENT_TYPES.values()


def found_ref_belongs_to(image_ref: str, user_id: str, found_item_id: str) -> bool:
    """True if image_ref is exactly found/{user_id}/{found_item_id}.{allowed ext}."""
    return image_ref_belongs_to(image_ref, user_id, found_item_id, prefix=FOUND_PREFIX)


def content_type_for_key(key: str) -> str:
    ext = key.rpartition(".")[2]
    for content_type, e in ALLOWED_CONTENT_TYPES.items():
        if e == ext:
            return content_type
    raise ValueError(f"Unknown image extension: {ext}")


def image_size(key: str) -> int:
    return get_s3_client().head_object(Bucket=S3_BUCKET_NAME, Key=key)["ContentLength"]
