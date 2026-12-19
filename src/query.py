"""
Data Pipeline — Query Lambda

Provides a read API over the DynamoDB table via API Gateway.

Endpoints:
  GET  /records?source=...&status=...&limit=...  — query by source or status
  GET  /records/{record_id}                       — get a single record
  GET  /stats                                     — aggregated pipeline stats
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

import boto3
from boto3.dynamodb.conditions import Attr
from botocore.exceptions import ClientError

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

TABLE_NAME = os.environ.get("DYNAMODB_TABLE", "data-pipeline-records")
ENVIRONMENT = os.environ.get("ENVIRONMENT", "dev")

dynamodb = boto3.resource("dynamodb")
table = dynamodb.Table(TABLE_NAME)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def json_response(status: int, body: dict) -> dict:
    """Standard API Gateway response."""
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(body, default=str),
    }


# ---------------------------------------------------------------------------
# Route handlers
# ---------------------------------------------------------------------------


def get_record(record_id: str) -> dict:
    """Fetch a single record by ID."""
    try:
        result = table.get_item(Key={"record_id": record_id})
    except ClientError as exc:
        logger.error("DynamoDB get_item error: %s", exc)
        return json_response(500, {"error": "Database error"})

    item = result.get("Item")
    if not item:
        return json_response(404, {"error": f"Record '{record_id}' not found"})

    return json_response(200, {"record": item})


def query_records(params: dict[str, str]) -> dict:
    """Query records with optional filters."""
    limit = min(int(params.get("limit", "100")), 1000)
    source = params.get("source")
    status = params.get("status")

    scan_kwargs: dict[str, Any] = {"Limit": limit}
    filter_expressions = []

    if source:
        filter_expressions.append(Attr("source_key").contains(source))
    if status:
        filter_expressions.append(Attr("status").eq(status))

    if filter_expressions:
        combined = filter_expressions[0]
        for expr in filter_expressions[1:]:
            combined = combined & expr
        scan_kwargs["FilterExpression"] = combined

    try:
        result = table.scan(**scan_kwargs)
    except ClientError as exc:
        logger.error("DynamoDB scan error: %s", exc)
        return json_response(500, {"error": "Database error"})

    return json_response(
        200,
        {
            "count": result["Count"],
            "records": result["Items"],
            "scanned": result["ScannedCount"],
        },
    )


def get_stats() -> dict:
    """Return aggregated pipeline statistics."""
    try:
        # Scan with a count-only projection to minimize read cost
        result = table.scan(Select="COUNT")
        total = result["Count"]

        # Count by status
        statuses = {}
        for status in ["ingested", "processed", "error"]:
            resp = table.scan(
                FilterExpression=Attr("status").eq(status),
                Select="COUNT",
            )
            statuses[status] = resp["Count"]

    except ClientError as exc:
        logger.error("DynamoDB stats error: %s", exc)
        return json_response(500, {"error": "Database error"})

    return json_response(
        200,
        {
            "total_records": total,
            "by_status": statuses,
            "environment": ENVIRONMENT,
        },
    )


# ---------------------------------------------------------------------------
# Lambda entry point
# ---------------------------------------------------------------------------


def lambda_handler(event: dict, context: Any) -> dict:
    """
    API Gateway HTTP API handler.

    Routes:
      GET /records            — list/query records
      GET /records/{id}       — single record
      GET /stats              — pipeline stats
    """
    route_key = event.get("routeKey", "")
    path_params = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}

    logger.info("Route: %s", route_key)

    if route_key == "GET /records/{record_id}":
        return get_record(path_params["record_id"])

    if route_key == "GET /records":
        return query_records(query_params)

    if route_key == "GET /stats":
        return get_stats()

    return json_response(404, {"error": f"Unknown route: {route_key}"})
