"""
Upload a local image to S3 using the connect_to_s3 helpers.

Usage:
    python experiment/upload_cat.py                      # uploads data/cat.webp
    python experiment/upload_cat.py path/to/image.jpg    # any other image
"""
import os
import sys
import uuid

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.append(ROOT)
from helper.database.connect_to_s3 import (
    S3_BUCKET_NAME, build_image_key, upload_image, image_exists, get_view_url,
)

EXTENSION_TO_CONTENT_TYPE = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".heic": "image/heic",
}

USER_ID = "test_user"


def main():
    image_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "data", "cat.webp")
    ext = os.path.splitext(image_path)[1].lower()
    content_type = EXTENSION_TO_CONTENT_TYPE.get(ext)
    if content_type is None:
        sys.exit(f"Unsupported file type: {ext}")

    with open(image_path, "rb") as f:
        data = f.read()

    item_id = f"item_{uuid.uuid4().hex[:12]}"
    key = build_image_key(USER_ID, item_id, content_type)

    upload_image(data, key, content_type)
    assert image_exists(key), "Upload did not land in S3"

    print(f"\nUploaded {os.path.basename(image_path)} ({len(data) / 1024:.1f} KB)")
    print(f"Bucket : {S3_BUCKET_NAME}")
    print(f"Key    : {key}   <- this is what goes in image_ref")
    print(f"View   : {get_view_url(key, expires=600)}")
    print("\n(View link works for 10 minutes.)")


if __name__ == "__main__":
    main()
