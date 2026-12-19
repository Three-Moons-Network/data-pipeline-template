"""
Tests for the ingest Lambda handler.

Uses moto for mocking AWS services — no real AWS calls in CI.
"""

from __future__ import annotations

import json
import os
from unittest.mock import patch

import boto3
import pytest
from moto import mock_aws

# Set env vars before importing handler
os.environ["DYNAMODB_TABLE"] = "test-records"
os.environ["ENVIRONMENT"] = "test"

from src.ingest import (
    enrich_record,
    generate_record_id,
    lambda_handler,
    parse_csv,
    parse_file,
    parse_json,
)

# ---------------------------------------------------------------------------
# parse_csv
# ---------------------------------------------------------------------------


class TestParseCsv:
    def test_basic_csv(self):
        content = (
            "name,email,amount\nAlice,alice@example.com,100\nBob,bob@example.com,200"
        )
        records = parse_csv(content)
        assert len(records) == 2
        assert records[0]["name"] == "Alice"
        assert records[1]["amount"] == "200"

    def test_strips_whitespace(self):
        content = "name , email\n  Alice , alice@example.com  "
        records = parse_csv(content)
        assert records[0]["name"] == "Alice"
        assert records[0]["email"] == "alice@example.com"

    def test_semicolon_delimiter(self):
        content = "name;amount\nAlice;100\nBob;200"
        records = parse_csv(content)
        assert len(records) == 2
        assert records[0]["name"] == "Alice"

    def test_empty_values(self):
        content = "name,email\nAlice,\nBob,bob@test.com"
        records = parse_csv(content)
        assert records[0]["email"] == ""

    def test_respects_max_records(self):
        lines = ["id,val"] + [f"{i},{i * 10}" for i in range(20000)]
        content = "\n".join(lines)
        with patch("src.ingest.MAX_RECORDS", 100):
            records = parse_csv(content)
        assert len(records) == 100


# ---------------------------------------------------------------------------
# parse_json
# ---------------------------------------------------------------------------


class TestParseJson:
    def test_array_of_objects(self):
        content = json.dumps([{"a": 1}, {"a": 2}])
        records = parse_json(content)
        assert len(records) == 2

    def test_newline_delimited(self):
        content = '{"a": 1}\n{"a": 2}\n{"a": 3}'
        records = parse_json(content)
        assert len(records) == 3

    def test_skips_blank_lines(self):
        content = '{"a": 1}\n\n{"a": 2}\n\n'
        records = parse_json(content)
        assert len(records) == 2


# ---------------------------------------------------------------------------
# parse_file
# ---------------------------------------------------------------------------


class TestParseFile:
    def test_csv_extension(self):
        records = parse_file("data.csv", "a,b\n1,2")
        assert len(records) == 1

    def test_json_extension(self):
        records = parse_file("data.json", '[{"x": 1}]')
        assert len(records) == 1

    def test_jsonl_extension(self):
        records = parse_file("data.jsonl", '{"x": 1}\n{"x": 2}')
        assert len(records) == 2

    def test_unsupported_raises(self):
        with pytest.raises(ValueError, match="Unsupported file type"):
            parse_file("data.xml", "<root/>")


# ---------------------------------------------------------------------------
# generate_record_id
# ---------------------------------------------------------------------------


class TestGenerateRecordId:
    def test_deterministic(self):
        id1 = generate_record_id("s3://bucket/key", {"a": 1})
        id2 = generate_record_id("s3://bucket/key", {"a": 1})
        assert id1 == id2

    def test_different_for_different_records(self):
        id1 = generate_record_id("s3://bucket/key", {"a": 1})
        id2 = generate_record_id("s3://bucket/key", {"a": 2})
        assert id1 != id2

    def test_different_for_different_sources(self):
        id1 = generate_record_id("s3://bucket/key1", {"a": 1})
        id2 = generate_record_id("s3://bucket/key2", {"a": 1})
        assert id1 != id2

    def test_length(self):
        rid = generate_record_id("source", {"x": 1})
        assert len(rid) == 16


# ---------------------------------------------------------------------------
# enrich_record
# ---------------------------------------------------------------------------


class TestEnrichRecord:
    def test_adds_metadata(self):
        enriched = enrich_record({"name": "Alice"}, "s3://b/k", 0)
        assert "record_id" in enriched
        assert enriched["source_key"] == "s3://b/k"
        assert enriched["row_index"] == 0
        assert enriched["status"] == "ingested"
        assert "ingested_at" in enriched
        assert "data" in enriched

    def test_data_is_json_string(self):
        enriched = enrich_record({"name": "Alice", "age": 30}, "s3://b/k", 0)
        parsed = json.loads(enriched["data"])
        assert parsed["name"] == "Alice"


# ---------------------------------------------------------------------------
# lambda_handler (integration with mocked S3 + DynamoDB)
# ---------------------------------------------------------------------------


@mock_aws
class TestLambdaHandler:
    def _setup_aws(self):
        """Create mock S3 bucket and DynamoDB table."""
        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="test-bucket")

        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
        dynamodb.create_table(
            TableName="test-records",
            KeySchema=[{"AttributeName": "record_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "record_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )
        return s3

    def _upload_csv(self, s3_client, key: str, content: str):
        s3_client.put_object(Bucket="test-bucket", Key=key, Body=content.encode())

    def _s3_event(self, key: str, size: int = 100) -> dict:
        return {
            "Records": [
                {
                    "s3": {
                        "bucket": {"name": "test-bucket"},
                        "object": {"key": key, "size": size},
                    }
                }
            ]
        }

    def test_csv_ingestion(self):
        s3_client = self._setup_aws()
        csv_data = "name,email\nAlice,alice@test.com\nBob,bob@test.com"
        self._upload_csv(s3_client, "incoming/test.csv", csv_data)

        result = lambda_handler(self._s3_event("incoming/test.csv"), None)
        assert result["results"][0]["status"] == "complete"
        assert result["results"][0]["records_parsed"] == 2
        assert result["results"][0]["records_written"] == 2

    def test_json_ingestion(self):
        s3_client = self._setup_aws()
        json_data = json.dumps([{"id": 1, "val": "a"}, {"id": 2, "val": "b"}])
        s3_client.put_object(
            Bucket="test-bucket", Key="incoming/data.json", Body=json_data.encode()
        )

        result = lambda_handler(self._s3_event("incoming/data.json"), None)
        assert result["results"][0]["records_parsed"] == 2

    def test_unsupported_file_returns_error(self):
        s3_client = self._setup_aws()
        s3_client.put_object(
            Bucket="test-bucket", Key="incoming/bad.xml", Body=b"<data/>"
        )

        result = lambda_handler(self._s3_event("incoming/bad.xml"), None)
        assert result["results"][0]["status"] == "error"

    def test_empty_event(self):
        result = lambda_handler({"Records": []}, None)
        assert result["results"] == []
