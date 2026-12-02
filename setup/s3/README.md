# S3 bucket setup

## Expire found-item photos (FR-08 privacy)

Photos of items the user found (`/api/v1/match`) are stored under `found/{user_id}/`.
Their Mongo record expires after 30 days (`found_items` TTL index). This lifecycle rule
deletes the photos after 31 days, including photos that were uploaded but never analysed.
Closet photos (`closet/`) are not affected. A found item saved to the closet is copied to
`closet/`, so it is kept.

**This changes the live bucket. Get the owner's yes before applying it.**

```bash
# see what is set now (an error "NoSuchLifecycleConfiguration" means nothing is set)
aws s3api get-bucket-lifecycle-configuration --bucket "$S3_BUCKET_NAME"

# apply. Warning: this REPLACES every existing lifecycle rule on the bucket.
# If the command above printed rules, merge them into the JSON file first.
aws s3api put-bucket-lifecycle-configuration --bucket "$S3_BUCKET_NAME" \
  --lifecycle-configuration file://setup/s3/found-photos-lifecycle.json

# check
aws s3api get-bucket-lifecycle-configuration --bucket "$S3_BUCKET_NAME"
```

S3 runs lifecycle rules about once a day, so an object can outlive 31 days by a day or so.

## Let the frontend upload photos (CORS)

The frontend (the separate Threadline-FE repo) uploads photos straight from the browser to S3 with a presigned
PUT URL. Browsers only allow that when the bucket has a CORS rule for the app's origin.
Add each deployed origin to `AllowedOrigins` in `setup/s3/cors.json` first.

**This changes the live bucket. Get the owner's yes before applying it.**

```bash
aws s3api get-bucket-cors --bucket "$S3_BUCKET_NAME"      # "NoSuchCORSConfiguration" = none set
# Warning: this REPLACES the bucket's existing CORS rules; merge them into the file first.
aws s3api put-bucket-cors --bucket "$S3_BUCKET_NAME" --cors-configuration file://setup/s3/cors.json
```
