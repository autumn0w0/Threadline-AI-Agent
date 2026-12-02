"""
Fill a demo user's closet with 14 sample items, so the outfit endpoints can be
tried without uploading photos. Images are not uploaded, so image URLs will 404.

    python -m scripts.seed_demo_closet                 # user "demo_user"
    python -m scripts.seed_demo_closet --user me_123
    python -m scripts.seed_demo_closet --clear         # remove the demo items again
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "test"))
from fake_closet import CLOSET  # noqa: E402

from data.collections import ITEMS  # noqa: E402
from helper.database.connect_to_mongo import connect_to_mongodb  # noqa: E402
from helper.settings import settings  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user", default="demo_user")
    parser.add_argument("--clear", action="store_true")
    args = parser.parse_args()

    client = connect_to_mongodb()
    items = client[settings.mongodb_database][ITEMS]
    ids = [f"{i['_id']}_{args.user}" for i in CLOSET]

    if args.clear:
        n = items.delete_many({"_id": {"$in": ids}, "user_id": args.user}).deleted_count
        print(f"Removed {n} demo items for {args.user}")
        return

    for doc, item_id in zip(CLOSET, ids):
        d = {**doc, "_id": item_id, "user_id": args.user,
             "image_ref": f"closet/{args.user}/{item_id}.png"}
        items.replace_one({"_id": item_id}, d, upsert=True)
    print(f"Seeded {len(ids)} items for {args.user} in {settings.mongodb_database}.closet_items")
    client.close()


if __name__ == "__main__":
    main()
