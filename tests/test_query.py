"""
Tests for the query Lambda handler.
"""

from __future__ import annotations

import json
import os

import boto3
from moto import mock_aws

os.environ["DYNAMODB_TABLE"] = "test-records"
os.environ["ENVIRONMENT"] = "test"

from src.query import lambda_handler


@mock_aws
class TestQueryHandler:
    def _setup_dynamodb(self):
        """Create mock DynamoDB table with sample records."""
        dynamodb = boto3.resource("dynamodb", region_name="us-east-1")
        table = dynamodb.create_table(
            TableName="test-records",
            KeySchema=[{"AttributeName": "record_id", "KeyType": "HASH"}],
            AttributeDefinitions=[{"AttributeName": "record_id", "AttributeType": "S"}],
            BillingMode="PAY_PER_REQUEST",
        )

        # Seed data
        table.put_item(
            Item={
                "record_id": "abc123",
                "source_key": "s3://bucket/incoming/test.csv",
                "status": "ingested",
                "data": json.dumps({"name": "Alice"}),
            }
        )
        table.put_item(
            Item={
                "record_id": "def456",
                "source_key": "s3://bucket/incoming/test.csv",
                "status": "processed",
                "data": json.dumps({"name": "Bob"}),
            }
        )
        return table

    def _event(
        self,
        route_key: str,
        path_params: dict | None = None,
        query_params: dict | None = None,
    ) -> dict:
        return {
            "routeKey": route_key,
            "pathParameters": path_params or {},
            "queryStringParameters": query_params or {},
        }

    def test_get_record_found(self):
        self._setup_dynamodb()
        result = lambda_handler(
            self._event(
                "GET /records/{record_id}", path_params={"record_id": "abc123"}
            ),
            None,
        )
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["record"]["record_id"] == "abc123"

    def test_get_record_not_found(self):
        self._setup_dynamodb()
        result = lambda_handler(
            self._event(
                "GET /records/{record_id}", path_params={"record_id": "nonexistent"}
            ),
            None,
        )
        assert result["statusCode"] == 404

    def test_list_records(self):
        self._setup_dynamodb()
        result = lambda_handler(self._event("GET /records"), None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["count"] == 2

    def test_list_records_with_status_filter(self):
        self._setup_dynamodb()
        result = lambda_handler(
            self._event("GET /records", query_params={"status": "ingested"}),
            None,
        )
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["count"] == 1

    def test_get_stats(self):
        self._setup_dynamodb()
        result = lambda_handler(self._event("GET /stats"), None)
        assert result["statusCode"] == 200
        body = json.loads(result["body"])
        assert body["total_records"] == 2
        assert body["by_status"]["ingested"] == 1
        assert body["by_status"]["processed"] == 1

    def test_unknown_route(self):
        self._setup_dynamodb()
        result = lambda_handler(self._event("DELETE /records"), None)
        assert result["statusCode"] == 404

    def test_cors_header(self):
        self._setup_dynamodb()
        result = lambda_handler(self._event("GET /stats"), None)
        assert result["headers"]["Access-Control-Allow-Origin"] == "*"
