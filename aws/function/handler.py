"""AWS Lambda: saves the previous day's public tenders from the PNCP API as one JSON file in S3.

Triggered once a day by EventBridge. `fetch_corpus.py` is copied next to this file by aws/deploy.sh,
so the download logic stays in one place (rag/fetch_corpus.py).
"""
import datetime
import json
import os

from fetch_corpus import collect

BRASILIA = datetime.timezone(datetime.timedelta(hours=-3))


def yesterday() -> str:
    return (datetime.datetime.now(BRASILIA) - datetime.timedelta(days=1)).strftime("%Y%m%d")


def handler(event, context, s3=None):
    day = (event or {}).get("day") or yesterday()
    if not (len(day) == 8 and day.isdigit()):
        raise ValueError(f"day must be YYYYMMDD, got {day!r}")
    docs = collect(day, day, int(os.environ.get("MAX_PAGES", "4")))
    if s3 is None:
        import boto3  # bundled in the Lambda runtime; imported here so tests run without it
        s3 = boto3.client("s3")
    key = f"pncp/{day}.json"
    s3.put_object(Bucket=os.environ["BUCKET"], Key=key, ContentType="application/json",
                  Body=json.dumps(docs, ensure_ascii=False).encode("utf-8"))
    summary = {"day": day, "tenders": len(docs), "key": key}
    print(json.dumps(summary))  # one structured line per run, searchable in CloudWatch Logs Insights
    return summary
