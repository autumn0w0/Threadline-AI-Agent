"""
Delete closet photos that never became closet items.

A closet photo is uploaded to S3 before it is analysed or saved, so a photo can be left
behind when the user gives up halfway, the app crashes, or the upload is never analysed.
(Rejected photos, e.g. an ID document, are deleted right away by the API.) Found-item
photos are not handled here: an S3 lifecycle rule expires them (setup/s3/README.md).

A photo is an orphan when it is older than `min_age` and no closet_items record points
to it. Waiting `min_age` (default 24 h, the draft lifetime) leaves time to finish an add.

    python -m scripts.cleanup_photos            # list orphans only
    python -m scripts.cleanup_photos --delete   # delete them
"""
from datetime import datetime, timedelta, timezone

from pymongo.database import Database

from data.collections import ITEMS
from helper.database import connect_to_s3 as s3
from helper.logger import get_logger

logger = get_logger(__name__)
DEFAULT_MIN_AGE = timedelta(hours=24)
BATCH = 500


def find_orphan_photos(db: Database, min_age: timedelta = DEFAULT_MIN_AGE,
                       now: datetime | None = None) -> list[str]:
    """Keys under closet/ older than min_age that no closet item uses."""
    cutoff = (now or datetime.now(timezone.utc)) - min_age
    old = [key for key, modified in s3.list_images(s3.CLOSET_PREFIX) if modified <= cutoff]
    orphans: list[str] = []
    for i in range(0, len(old), BATCH):
        batch = old[i:i + BATCH]
        used = {d["image_ref"] for d in db[ITEMS].find({"image_ref": {"$in": batch}}, {"image_ref": 1})}
        orphans += [k for k in batch if k not in used]
    return orphans


def delete_orphan_photos(db: Database, min_age: timedelta = DEFAULT_MIN_AGE, *, dry_run: bool = True) -> list[str]:
    """Find orphans and (unless dry_run) delete them. Returns the keys found."""
    orphans = find_orphan_photos(db, min_age)
    if not dry_run:
        for key in orphans:
            s3.delete_image(key)
    logger.info(f"{len(orphans)} orphan closet photo(s){' (dry run, nothing deleted)' if dry_run else ' deleted'}")
    return orphans
