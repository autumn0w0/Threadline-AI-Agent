"""Small helpers shared by the route modules."""
import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from fastapi import HTTPException, status

from data.schemas import GarmentSuggestion, UploadUrlResponse
from helper.database import connect_to_s3 as s3
from helper.logger import get_logger
from helper.settings import settings

logger = get_logger(__name__)


def now() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    """e.g. new_id("itm") -> "itm_3f9c..." (20 hex chars)."""
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def upload_url_response(item_id: str, build_key: Callable[[str, str, str], str], user_id: str,
                        content_type: str) -> UploadUrlResponse:
    """Presigned S3 PUT for a new photo; an unsupported content type is a 415."""
    try:
        key = build_key(user_id, item_id, content_type)
    except ValueError as e:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(e)) from e
    return UploadUrlResponse(
        item_id=item_id, image_ref=key, upload_url=s3.get_upload_url(key, content_type),
        expires_in=s3.UPLOAD_URL_EXPIRES, required_headers={"Content-Type": content_type},
    )


# 422 messages for photos that are not a real garment; the photo is deleted in every case
REJECT_MESSAGES = {
    "document": "This looks like a document or ID, not clothing. We deleted the photo.",
    "drawing": "This looks like a drawing. Please use a real photo of the garment. We deleted the drawing.",
}
NOT_CLOTHING = "This photo doesn't look like a clothing item. We deleted the photo."


def analyze_uploaded_photo(image_ref: str, user_id: str, analyze: Callable[..., GarmentSuggestion],
                           log_label: str,
                           on_reject: Callable[[GarmentSuggestion], None] | None = None) -> GarmentSuggestion:
    """
    Check the uploaded photo (exists, not too large), run the vision analysis and
    reject photos that are not a real garment (drawings, documents, anything else):
    the photo is deleted from S3 at once, `on_reject` runs (e.g. to remember the
    rejection) and the caller gets a 422. `analyze` is passed in so each route keeps
    its own patchable reference to analyze_garment.
    """
    if not s3.image_exists(image_ref):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Image not uploaded yet")
    if s3.image_size(image_ref) > settings.max_image_bytes:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Image is too large")
    image = s3.download_image(image_ref)
    try:
        suggestion = analyze(image, s3.content_type_for_key(image_ref), user_id=user_id)
    except Exception as e:
        logger.error(f"{log_label} failed: {e}", exc_info=True)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not analyse the image, please try again") from e
    if not suggestion.is_garment:
        logger.info(f"{log_label}: rejected ({suggestion.image_kind or 'not a garment'}), deleting {image_ref}")
        delete_photo_quietly(image_ref)
        if on_reject:
            on_reject(suggestion)
        raise HTTPException(422, REJECT_MESSAGES.get(suggestion.image_kind or "", NOT_CLOTHING))
    return suggestion


def safe_view_url(image_ref: str) -> str | None:
    """Presigned GET URL, or None (logged) if S3 can't give one: a missing photo shouldn't fail the response."""
    try:
        return s3.get_view_url(image_ref)
    except Exception as e:
        logger.warning(f"No view URL for {image_ref}: {e}")
        return None


def delete_photo_quietly(image_ref: str) -> None:
    """Delete a photo; an S3 error is logged, not raised (the DB record is what the user sees)."""
    try:
        s3.delete_image(image_ref)
    except Exception as e:
        logger.warning(f"Could not delete image {image_ref}: {e}")
