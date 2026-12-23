"""
Quick end-to-end check of the S3 setup: upload -> exists -> presigned URL -> delete.

Usage:
    python test/s3_check.py
"""
import os
import sys

sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from helper.database.connect_to_s3 import (
    S3_BUCKET_NAME, build_image_key, upload_image, image_exists,
    get_view_url, delete_image,
)

# 1x1 transparent PNG
TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


def main():
    key = build_image_key("test_user", "test_item", "image/png")
    print(f"Bucket: {S3_BUCKET_NAME}\nKey:    {key}\n")

    upload_image(TINY_PNG, key, "image/png")
    print("✓ upload")
    assert image_exists(key), "object not found after upload"
    print("✓ exists")
    print(f"✓ view URL: {get_view_url(key, expires=60)[:90]}...")
    delete_image(key)
    assert not image_exists(key), "object still there after delete"
    print("✓ delete\n\nS3 setup works.")


if __name__ == "__main__":
    main()
