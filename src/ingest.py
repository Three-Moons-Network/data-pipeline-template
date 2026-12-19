"""
Data Pipeline — Ingest Lambda

Triggered by S3 PutObject events. Reads the uploaded file (CSV or JSON),
validates and normalizes the records, then writes them to DynamoDB.

Supports:
  - CSV files (auto-detects delimiter)
  - JSON files (array of objects or newline-delimited)

Each record gets:
  - A deterministic record_id (hash of source + row content)
  - Ingestion metadata (source_key, timestamp, status)
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import time
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

TABLE_NAME = os.environ.get("DYNAMODB_TABLE", "data-pipeline-records")
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")
MAX_BATCH_SIZE = 25  # DynamoDB batch_write limit
MAX_RECORDS = int(os.environ.get("MAX_RECORDS_PER_FILE", "10000"))

s3 = boto3.client("s3")
dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def parse_csv(content: str) -> list[dict[str, str]]:
    """Parse CSV content into a list of dicts."""
    # Sniff delimiter
    sample = content[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel

    reader = csv.DictReader(io.StringIO(content), dialect=dialect)
    records = []
    for i, row in enumerate(reader):
        if i >= MAX_RECORDS:
            logger.warning("Truncated at %d records (max %d)", MAX_RECORDS, MAX_RECORDS)
            break
        # Strip whitespace from keys and values
        clean = {k.strip(): v.strip() if v else "" for k, v in row.items() if k}
        records.append(clean)
    return records


def parse_json(content: str) -> list[dict[str, Any]]:
    """Parse JSON content — supports arrays or newline-delimited."""
    content = content.strip()

    # Try array first
    if content.startswith("["):
        data = json.loads(content)
        if not isinstance(data, list):
            raise ValueError("JSON root must be an array of objects")
        return data[:MAX_RECORDS]

    # Newline-delimited JSON
    records = []
    for line in content.splitlines():
        line = line.strip()
        if not line:
            continue
        records.append(json.loads(line))
        if len(records) >= MAX_RECORDS:
            break
    return records


def parse_file(key: str, content: str) -> list[dict[str, Any]]:
    """Route to the correct parser based on file extension."""
    lower = key.lower()
    if lower.endswith((".csv", ".tsv")):
        return parse_csv(content)
    elif lower.endswith((".json", ".jsonl")):
        return parse_json(content)
    else:
        raise ValueError(
            f"Unsupported file type: {key}. Expected .csv, .tsv, .json, or .jsonl"
        )


# ---------------------------------------------------------------------------
# Record enrichment
# ---------------------------------------------------------------------------


def generate_record_id(source_key: str, record: dict) -> str:
    """Deterministic ID from source + record content for idempotency."""
    content = json.dumps(record, sort_keys=True, default=str)
    raw = f"{source_key}:{content}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def enrich_record(record: dict, source_key: str, index: int) -> dict:
    """Add pipeline metadata to a record."""
    record_id = generate_record_id(source_key, record)
    now = datetime.now(UTC).isoformat()

    return {
        "record_id": record_id,
        "source_key": source_key,
        "row_index": index,
        "ingested_at": now,
        "environment": ENVIRONMENT,
        "status": "ingested",
        "data": json.dumps(record, default=str),  # Store original as JSON string
    }


# ---------------------------------------------------------------------------
# DynamoDB writes
# ---------------------------------------------------------------------------


def batch_write_records(records: list[dict]) -> tuple[int, int]:
    """Write records to DynamoDB in batches. Returns (success_count, error_count)."""
    success = 0
    errors = 0

    for i in range(0, len(records), MAX_BATCH_SIZE):
        batch = records[i : i + MAX_BATCH_SIZE]
        try:
            with table.batch_writer() as writer:
                for record in batch:
                    writer.put_item(Item=record)
            success += len(batch)
        except ClientError as exc:
            logger.error("Batch write failed at offset %d: %s", i, exc)
            errors += len(batch)

    return success, errors


# ---------------------------------------------------------------------------
# Lambda entry point
# ---------------------------------------------------------------------------


def lambda_handler(event: dict, context: Any) -> dict:
    """
    Triggered by S3 PutObject events.

    Reads the uploaded file, parses it, enriches each record with metadata,
    and writes to DynamoDB in batches.
    """
    results = []

    for record in event.get("Records", []):
        s3_info = record["s3"]
        bucket = s3_info["bucket"]["name"]
        key = s3_info["object"]["key"]
        size = s3_info["object"].get("size", 0)

        logger.info("Processing: s3://%s/%s (%d bytes)", bucket, key, size)
        start = time.monotonic()

        try:
            # Read file from S3
            response = s3.get_object(Bucket=bucket, Key=key)
            content = response["Body"].read().decode("utf-8")

            # Parse
            raw_records = parse_file(key, content)
            logger.info("Parsed %d records from %s", len(raw_records), key)

            # Enrich
            enriched = [
                enrich_record(rec, f"s3://{bucket}/{key}", idx)
                for idx, rec in enumerate(raw_records)
            ]

            # Write to DynamoDB
            success, errors = batch_write_records(enriched)

            elapsed_ms = int((time.monotonic() - start) * 1000)

            result = {
                "source": f"s3://{bucket}/{key}",
                "records_parsed": len(raw_records),
                "records_written": success,
                "records_failed": errors,
                "elapsed_ms": elapsed_ms,
                "status": "complete" if errors == 0 else "partial",
            }

            logger.info("Ingestion result", extra=result)
            results.append(result)

        except Exception:
            logger.exception("Failed to process s3://%s/%s", bucket, key)
            results.append(
                {
                    "source": f"s3://{bucket}/{key}",
                    "status": "error",
                    "error": "See CloudWatch logs for details",
                }
            )

    return {"results": results}
