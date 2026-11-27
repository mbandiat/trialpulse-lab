import csv, io, json, urllib.parse
import boto3

EXPECTED = {"patient_id", "site_id", "trial_id", "enrolled_on", "trial_arm", "load_date"}
MAX_BYTES = 1_000_000
s3 = boto3.client("s3")

def handler(event, context):
    rec = event["Records"][0]["s3"]
    bucket = rec["bucket"]["name"]
    key = urllib.parse.unquote_plus(rec["object"]["key"])
    size = rec["object"].get("size", 0)

    if size == 0:
        raise ValueError(f"EMPTY_FILE {key}")
    if size > MAX_BYTES:
        raise ValueError(f"OVERSIZED_FILE {key} bytes={size}")

    head = s3.get_object(Bucket=bucket, Key=key, Range="bytes=0-2047")
    header = next(csv.reader(io.StringIO(head["Body"].read().decode())))
    missing = EXPECTED - set(header)
    if missing:
        raise ValueError(f"MISSING_COLUMNS {key} {sorted(missing)}")

    print(json.dumps({"status": "valid", "key": key, "bytes": size}))
