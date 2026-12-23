"""
Delete closet photos in S3 that never became closet items (see pipelines/photo_cleanup.py).

    python -m scripts.cleanup_photos               # dry run: list what would be deleted
    python -m scripts.cleanup_photos --delete      # delete
    python -m scripts.cleanup_photos --hours 48    # only photos older than 48 h (default 24)

Run it once a day (cron or a scheduled job) once the app has real users.
"""
import argparse
import sys
from datetime import timedelta

from helper.database.connect_to_mongo import connect_to_mongodb
from helper.settings import settings
from pipelines.photo_cleanup import delete_orphan_photos


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--delete", action="store_true", help="delete (default: only list)")
    parser.add_argument("--hours", type=float, default=24, help="minimum photo age in hours")
    args = parser.parse_args()

    client = connect_to_mongodb()
    if client is None:
        sys.exit("Could not connect to MongoDB.")
    keys = delete_orphan_photos(client[settings.mongodb_database], timedelta(hours=args.hours),
                                dry_run=not args.delete)
    for key in keys:
        print(key)
    print(f"{len(keys)} orphan photo(s) {'deleted' if args.delete else 'found (dry run; add --delete to remove)'}")


if __name__ == "__main__":
    main()
