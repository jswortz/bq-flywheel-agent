"""Synthetic Failure Traffic Generator for GEAP Coordinator Agent (geap-tour).

Populates BigQuery otel_spans_v1 table with diverse failure scenarios:
1. Tool Schema Mismatch & Invalid SQL Syntax
2. Tool Argument Hallucination & Unknown Parameters
3. Control Flow Infinite Loops & SLA Target Breaches
4. Context Truncation & Grounding Violations
"""

import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

from google.cloud import bigquery

PROJECT_ID = os.getenv("GCP_PROJECT_ID", "wortz-project-352116")
DATASET_ID = os.getenv("BQ_TELEMETRY_DATASET", "geap_telemetry")
TABLE_ID = os.getenv("BQ_TELEMETRY_TABLE", "otel_spans_v1")
FULL_TABLE_ID = f"{PROJECT_ID}.{DATASET_ID}.{TABLE_ID}"


def generate_failure_traffic(count: int = 10) -> None:
    """Generates synthetic failure traces and inserts them into BigQuery."""
    client = bigquery.Client(project=PROJECT_ID)
    rows_to_insert = []
    now = datetime.now(timezone.utc)

    print(f"Generating {count} synthetic failure scenarios for table {FULL_TABLE_ID}...")

    # Scenario 1: Tool Schema Mismatch (Special Characters in SQL Column Name)
    for i in range(1, (count // 4) + 1):
        trace_id = f"tr-gen-schema-{uuid.uuid4().hex[:8]}"
        t_start = (now - timedelta(minutes=5 * i)).isoformat()
        t_end = (now - timedelta(minutes=5 * i - 1)).isoformat()

        rows_to_insert.extend(
            [
                {
                    "trace_id": trace_id,
                    "span_id": f"sp-root-{trace_id}",
                    "parent_span_id": None,
                    "name": "adk.workflow.run",
                    "kind": "INTERNAL",
                    "start_time": t_start,
                    "end_time": t_end,
                    "attributes": [
                        {"key": "agent.name", "value": "geap-tour-coordinator"},
                        {"key": "session.id", "value": f"sess-schema-{i}"},
                        {
                            "key": "user.query",
                            "value": "Select column total-user-count from dataset analytics.users",
                        },
                        {
                            "key": "final.output",
                            "value": "Query error: Unquoted hyphenated column name.",
                        },
                    ],
                    "events": [],
                    "status": {
                        "code": "ERROR",
                        "description": "SyntaxError: Unquoted column 'total-user-count'",
                    },
                },
                {
                    "trace_id": trace_id,
                    "span_id": f"sp-tool-{trace_id}",
                    "parent_span_id": f"sp-root-{trace_id}",
                    "name": "adk.tool.call",
                    "kind": "INTERNAL",
                    "start_time": t_start,
                    "end_time": t_end,
                    "attributes": [
                        {"key": "tool.name", "value": "execute_bq_query"},
                        {
                            "key": "tool.arguments",
                            "value": '{"query": "SELECT total-user-count FROM analytics.users"}',
                        },
                        {
                            "key": "tool.error",
                            "value": "SyntaxError: Unquoted column name 'total-user-count'",
                        },
                    ],
                    "events": [],
                    "status": {
                        "code": "ERROR",
                        "description": "SyntaxError: Unquoted column name 'total-user-count'",
                    },
                },
            ]
        )

    # Scenario 2: Tool Argument Hallucination
    for i in range(1, (count // 4) + 1):
        trace_id = f"tr-gen-hallucinate-{uuid.uuid4().hex[:8]}"
        t_start = (now - timedelta(minutes=7 * i)).isoformat()
        t_end = (now - timedelta(minutes=7 * i - 1)).isoformat()

        rows_to_insert.extend(
            [
                {
                    "trace_id": trace_id,
                    "span_id": f"sp-root-{trace_id}",
                    "parent_span_id": None,
                    "name": "adk.workflow.run",
                    "kind": "INTERNAL",
                    "start_time": t_start,
                    "end_time": t_end,
                    "attributes": [
                        {"key": "agent.name", "value": "geap-tour-coordinator"},
                        {"key": "session.id", "value": f"sess-hallucinate-{i}"},
                        {
                            "key": "user.query",
                            "value": "Search logs with deep_regex_scan enabled",
                        },
                        {
                            "key": "final.output",
                            "value": "Tool failed due to non-existent tool parameter.",
                        },
                    ],
                    "events": [],
                    "status": {
                        "code": "ERROR",
                        "description": "InvalidArgument: Unknown parameter 'deep_regex_scan'",
                    },
                },
                {
                    "trace_id": trace_id,
                    "span_id": f"sp-tool-{trace_id}",
                    "parent_span_id": f"sp-root-{trace_id}",
                    "name": "adk.tool.call",
                    "kind": "INTERNAL",
                    "start_time": t_start,
                    "end_time": t_end,
                    "attributes": [
                        {"key": "tool.name", "value": "search_logs"},
                        {
                            "key": "tool.arguments",
                            "value": '{"query": "error", "deep_regex_scan": true}',
                        },
                        {
                            "key": "tool.error",
                            "value": "InvalidArgument: 'deep_regex_scan' is not a valid parameter.",
                        },
                    ],
                    "events": [],
                    "status": {
                        "code": "ERROR",
                        "description": "InvalidArgument: Unknown parameter 'deep_regex_scan'",
                    },
                },
            ]
        )

    # Scenario 3: Control Flow Retry Loop & SLA Target Breached
    for i in range(1, (count // 4) + 1):
        trace_id = f"tr-gen-loop-{uuid.uuid4().hex[:8]}"
        t_start = (now - timedelta(minutes=10 * i)).isoformat()
        t_end = (now - timedelta(minutes=10 * i - 15)).isoformat()  # 15 min duration

        rows_to_insert.extend(
            [
                {
                    "trace_id": trace_id,
                    "span_id": f"sp-root-{trace_id}",
                    "parent_span_id": None,
                    "name": "adk.workflow.run",
                    "kind": "INTERNAL",
                    "start_time": t_start,
                    "end_time": t_end,
                    "attributes": [
                        {"key": "agent.name", "value": "geap-tour-coordinator"},
                        {"key": "session.id", "value": f"sess-loop-{i}"},
                        {
                            "key": "user.query",
                            "value": "Monitor Cloud Dataproc job status until complete",
                        },
                        {
                            "key": "final.output",
                            "value": "Loop count exceeded max retries.",
                        },
                    ],
                    "events": [],
                    "status": {
                        "code": "ERROR",
                        "description": "SLA Target Breached: Trajectory latency 900000ms > 5000ms",
                    },
                },
                {
                    "trace_id": trace_id,
                    "span_id": f"sp-tool-{trace_id}-1",
                    "parent_span_id": f"sp-root-{trace_id}",
                    "name": "adk.tool.call",
                    "kind": "INTERNAL",
                    "start_time": t_start,
                    "end_time": t_end,
                    "attributes": [
                        {"key": "tool.name", "value": "get_dataproc_job_status"},
                        {
                            "key": "tool.arguments",
                            "value": '{"job_id": "batch-job-999"}',
                        },
                        {
                            "key": "tool.error",
                            "value": "504 Gateway Timeout: Cluster unavailable",
                        },
                    ],
                    "events": [],
                    "status": {"code": "ERROR", "description": "504 Gateway Timeout"},
                },
                {
                    "trace_id": trace_id,
                    "span_id": f"sp-tool-{trace_id}-2",
                    "parent_span_id": f"sp-root-{trace_id}",
                    "name": "adk.tool.call",
                    "kind": "INTERNAL",
                    "start_time": t_start,
                    "end_time": t_end,
                    "attributes": [
                        {"key": "tool.name", "value": "get_dataproc_job_status"},
                        {
                            "key": "tool.arguments",
                            "value": '{"job_id": "batch-job-999"}',
                        },
                        {
                            "key": "tool.error",
                            "value": "504 Gateway Timeout: Cluster unavailable",
                        },
                    ],
                    "events": [],
                    "status": {"code": "ERROR", "description": "504 Gateway Timeout"},
                },
            ]
        )

    errors = client.insert_rows_json(FULL_TABLE_ID, rows_to_insert)
    if not errors:
        print(f"Successfully streamed {len(rows_to_insert)} failure span rows into BigQuery.")
    else:
        print(f"Encountered errors inserting rows into BigQuery: {errors}", file=sys.stderr)


if __name__ == "__main__":
    generate_failure_traffic(count=12)
