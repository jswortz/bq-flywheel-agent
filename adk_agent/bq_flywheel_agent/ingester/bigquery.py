"""BigQuery OpenTelemetry (OTel) trace ingester."""

import logging
from typing import Any

from bq_flywheel_agent.config import Settings, settings
from bq_flywheel_agent.ingester.redactor import PIIRedactor
from bq_flywheel_agent.models import (
    RawOTelSpan,
    RawSpanAttribute,
    RawSpanEvent,
    RawSpanStatus,
)

logger = logging.getLogger(__name__)


class BQTraceIngester:
    """Ingests raw OpenTelemetry trace spans from BigQuery otel_spans_v1 table."""

    def __init__(self, cfg: Settings | None = None, bq_client: Any | None = None):
        self.cfg = cfg or settings
        self.bq_client = bq_client

    def _get_client(self) -> Any:
        """Lazy initialization of BigQuery client if not provided."""
        if self.bq_client is None:
            try:
                from google.cloud import bigquery

                self.bq_client = bigquery.Client(project=self.cfg.gcp_project_id)
            except Exception as e:
                logger.warning(f"Could not initialize BigQuery client automatically: {e}")
                raise RuntimeError(
                    "BigQuery client not available. Use mock mode or configure GCP credentials."
                ) from e
        return self.bq_client

    def fetch_raw_spans(
        self,
        agent_name: str | None = None,
        hours: float | None = 24.0,
        limit: int = 1000,
    ) -> list[RawOTelSpan]:
        """Queries BigQuery table for historical trace spans matching criteria.

        ``hours=None`` drops the time-window filter (all-time), keeping the report
        reproducible regardless of when it is run. ``hours`` is int-cast into the SQL
        (injection-safe); ``agent_name`` and ``limit`` are bound parameters.
        """
        target_agent = agent_name or self.cfg.target_agent_name
        table_id = self.cfg.full_table_id

        time_filter = (
            ""
            if hours is None
            else (
                "\n              AND start_time >= "
                f"TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL {int(hours)} HOUR)"
            )
        )

        query = f"""
        SELECT
            trace_id,
            span_id,
            parent_span_id,
            name,
            kind,
            CAST(start_time AS STRING) AS start_time,
            CAST(end_time AS STRING) AS end_time,
            attributes,
            events,
            status
        FROM `{table_id}`
        WHERE trace_id IN (
            SELECT DISTINCT trace_id
            FROM `{table_id}`, UNNEST(attributes) attr
            WHERE attr.key = 'agent.name' AND attr.value = @agent_name{time_filter}
        )
        ORDER BY start_time ASC
        LIMIT @limit
        """

        try:
            from google.cloud import bigquery

            client = self._get_client()
            job_config = bigquery.QueryJobConfig(
                query_parameters=[
                    bigquery.ScalarQueryParameter("agent_name", "STRING", target_agent),
                    bigquery.ScalarQueryParameter("limit", "INT64", limit),
                ]
            )
            query_job = client.query(query, job_config=job_config)
            rows = query_job.result()

            spans: list[RawOTelSpan] = []
            for row in rows:
                span_data = dict(row)
                parsed_span = self._parse_bq_row(span_data)
                spans.append(parsed_span)
            return spans
        except Exception as e:
            logger.error(f"Error executing BigQuery trace query: {e}")
            raise

    def _parse_bq_row(self, row: dict[str, Any]) -> RawOTelSpan:
        """Parses a dictionary representing a BQ row into a RawOTelSpan."""
        raw_attrs = row.get("attributes") or []
        attributes = [
            RawSpanAttribute(
                key=str(item.get("key", "")),
                value=PIIRedactor.redact_text(str(item.get("value", ""))),
            )
            for item in raw_attrs
        ]

        raw_events = row.get("events") or []
        events = []
        for evt in raw_events:
            evt_attrs = [
                RawSpanAttribute(
                    key=str(a.get("key", "")),
                    value=PIIRedactor.redact_text(str(a.get("value", ""))),
                )
                for a in (evt.get("attributes") or [])
            ]
            events.append(
                RawSpanEvent(
                    name=str(evt.get("name", "")),
                    timestamp=str(evt.get("timestamp")) if evt.get("timestamp") else None,
                    attributes=evt_attrs,
                )
            )

        status_data = row.get("status") or {}
        status = RawSpanStatus(
            code=str(status_data.get("code", "OK")),
            description=PIIRedactor.redact_text(str(status_data.get("description", "")))
            if status_data.get("description")
            else None,
        )

        return RawOTelSpan(
            trace_id=str(row.get("trace_id", "")),
            span_id=str(row.get("span_id", "")),
            parent_span_id=str(row.get("parent_span_id")) if row.get("parent_span_id") else None,
            name=str(row.get("name", "")),
            kind=str(row.get("kind", "INTERNAL")),
            start_time=str(row.get("start_time", "")),
            end_time=str(row.get("end_time", "")),
            attributes=attributes,
            events=events,
            status=status,
        )

    def generate_mock_spans(self, cohort_size: int = 5) -> list[RawOTelSpan]:
        """Generates realistic synthetic OTel trace spans for offline testing."""
        spans: list[RawOTelSpan] = []

        # Generate sample trace 1: Successful execution
        trace1_id = "tr-mock-success-001"
        spans.extend(
            [
                RawOTelSpan(
                    trace_id=trace1_id,
                    span_id="sp-root-1",
                    name="adk.workflow.run",
                    start_time="2026-08-07T10:00:00.000Z",
                    end_time="2026-08-07T10:00:02.500Z",
                    attributes=[
                        RawSpanAttribute(key="agent.name", value="geap-tour-coordinator"),
                        RawSpanAttribute(key="session.id", value="sess-101"),
                        RawSpanAttribute(
                            key="user.query",
                            value="Find top 5 BigQuery datasets in project demo-proj",
                        ),
                        RawSpanAttribute(
                            key="final.output",
                            value="Top 5 datasets: sales, users, telemetry, logs, analytics.",
                        ),
                    ],
                ),
                RawOTelSpan(
                    trace_id=trace1_id,
                    span_id="sp-step-1",
                    parent_span_id="sp-root-1",
                    name="adk.agent.step",
                    start_time="2026-08-07T10:00:00.100Z",
                    end_time="2026-08-07T10:00:02.400Z",
                    attributes=[
                        RawSpanAttribute(key="step.number", value="1"),
                        RawSpanAttribute(
                            key="system.instruction",
                            value="Expert coordinator agent for GCP BigQuery operations.",
                        ),
                        RawSpanAttribute(
                            key="prompt",
                            value="Find top 5 BigQuery datasets in project demo-proj",
                        ),
                        RawSpanAttribute(
                            key="model.response",
                            value="Calling list_datasets tool to find datasets.",
                        ),
                    ],
                ),
                RawOTelSpan(
                    trace_id=trace1_id,
                    span_id="sp-tool-1",
                    parent_span_id="sp-step-1",
                    name="adk.tool.call",
                    start_time="2026-08-07T10:00:00.500Z",
                    end_time="2026-08-07T10:00:01.800Z",
                    attributes=[
                        RawSpanAttribute(key="tool.name", value="list_datasets"),
                        RawSpanAttribute(key="tool.arguments", value='{"project_id": "demo-proj"}'),
                        RawSpanAttribute(
                            key="tool.output",
                            value='["sales_data", "user_events", "telemetry", "logs", "analytics"]',
                        ),
                    ],
                    status=RawSpanStatus(code="OK"),
                ),
            ]
        )

        # Generate sample trace 2: Degraded trace - Tool argument schema mismatch
        trace2_id = "tr-mock-degraded-schema-002"
        spans.extend(
            [
                RawOTelSpan(
                    trace_id=trace2_id,
                    span_id="sp-root-2",
                    name="adk.workflow.run",
                    start_time="2026-08-07T11:00:00.000Z",
                    end_time="2026-08-07T11:00:08.200Z",
                    attributes=[
                        RawSpanAttribute(key="agent.name", value="geap-tour-coordinator"),
                        RawSpanAttribute(key="session.id", value="sess-102"),
                        RawSpanAttribute(
                            key="user.query", value="Query table telemetry.otel_spans_v1"
                        ),
                        RawSpanAttribute(
                            key="final.output",
                            value="Failed to query table due to invalid column parameters.",
                        ),
                    ],
                ),
                RawOTelSpan(
                    trace_id=trace2_id,
                    span_id="sp-step-2",
                    parent_span_id="sp-root-2",
                    name="adk.agent.step",
                    start_time="2026-08-07T11:00:00.100Z",
                    end_time="2026-08-07T11:00:08.100Z",
                    attributes=[
                        RawSpanAttribute(key="step.number", value="1"),
                        RawSpanAttribute(key="prompt", value="Query table telemetry.otel_spans_v1"),
                    ],
                ),
                RawOTelSpan(
                    trace_id=trace2_id,
                    span_id="sp-tool-2",
                    parent_span_id="sp-step-2",
                    name="adk.tool.call",
                    start_time="2026-08-07T11:00:01.000Z",
                    end_time="2026-08-07T11:00:07.500Z",
                    attributes=[
                        RawSpanAttribute(key="tool.name", value="execute_bq_query"),
                        RawSpanAttribute(
                            key="tool.arguments",
                            value='{"query": "SELECT unquoted-col FROM telemetry.otel_spans_v1"}',
                        ),
                        RawSpanAttribute(
                            key="tool.error",
                            value="SyntaxError: Unquoted column name with dash 'unquoted-col'",
                        ),
                    ],
                    status=RawSpanStatus(
                        code="ERROR",
                        description="SyntaxError: Unquoted column name with dash 'unquoted-col'",
                    ),
                ),
            ]
        )

        # Generate sample trace 3: Control flow loop & SLA breach
        trace3_id = "tr-mock-degraded-loop-003"
        spans.extend(
            [
                RawOTelSpan(
                    trace_id=trace3_id,
                    span_id="sp-root-3",
                    name="adk.workflow.run",
                    start_time="2026-08-07T12:00:00.000Z",
                    end_time="2026-08-07T12:00:15.000Z",
                    attributes=[
                        RawSpanAttribute(key="agent.name", value="geap-tour-coordinator"),
                        RawSpanAttribute(key="session.id", value="sess-103"),
                        RawSpanAttribute(
                            key="user.query",
                            value="Check status of BigQuery transfer pipeline",
                        ),
                        RawSpanAttribute(
                            key="final.output",
                            value="Unable to verify status after multiple retries.",
                        ),
                    ],
                ),
                RawOTelSpan(
                    trace_id=trace3_id,
                    span_id="sp-step-3",
                    parent_span_id="sp-root-3",
                    name="adk.agent.step",
                    start_time="2026-08-07T12:00:00.100Z",
                    end_time="2026-08-07T12:00:14.900Z",
                    attributes=[
                        RawSpanAttribute(key="step.number", value="1"),
                        RawSpanAttribute(
                            key="prompt",
                            value="Check status of BigQuery transfer pipeline",
                        ),
                    ],
                ),
                RawOTelSpan(
                    trace_id=trace3_id,
                    span_id="sp-tool-3a",
                    parent_span_id="sp-step-3",
                    name="adk.tool.call",
                    start_time="2026-08-07T12:00:01.000Z",
                    end_time="2026-08-07T12:00:07.000Z",
                    attributes=[
                        RawSpanAttribute(key="tool.name", value="get_transfer_config"),
                        RawSpanAttribute(key="tool.arguments", value='{"transfer_id": "12345"}'),
                        RawSpanAttribute(
                            key="tool.error", value="404 Not Found: Transfer ID 12345"
                        ),
                    ],
                    status=RawSpanStatus(code="ERROR", description="404 Not Found"),
                ),
                RawOTelSpan(
                    trace_id=trace3_id,
                    span_id="sp-tool-3b",
                    parent_span_id="sp-step-3",
                    name="adk.tool.call",
                    start_time="2026-08-07T12:00:08.000Z",
                    end_time="2026-08-07T12:00:14.000Z",
                    attributes=[
                        RawSpanAttribute(key="tool.name", value="get_transfer_config"),
                        RawSpanAttribute(key="tool.arguments", value='{"transfer_id": "12345"}'),
                        RawSpanAttribute(
                            key="tool.error", value="404 Not Found: Transfer ID 12345"
                        ),
                    ],
                    status=RawSpanStatus(code="ERROR", description="404 Not Found"),
                ),
            ]
        )

        return spans
