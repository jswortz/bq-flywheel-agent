"""Unit tests for TrajectoryParser."""

from bq_flywheel_agent.ingester.bigquery import BQTraceIngester
from bq_flywheel_agent.parser.span_tree import TrajectoryParser


def test_parse_mock_spans():
    ingester = BQTraceIngester()
    mock_spans = ingester.generate_mock_spans()
    assert len(mock_spans) > 0

    trajectories = TrajectoryParser.parse_spans(mock_spans)
    assert len(trajectories) == 3

    # Check first trace (successful trace)
    t1 = next(t for t in trajectories if t.trace_id == "tr-mock-success-001")
    assert t1.user_query == "Find top 5 BigQuery datasets in project demo-proj"
    assert len(t1.steps) == 1
    assert t1.steps[0].tool_calls[0].tool_name == "list_datasets"
    assert not t1.steps[0].tool_calls[0].is_error
    assert t1.total_latency_ms > 0

    # Check second trace (degraded schema trace)
    t2 = next(t for t in trajectories if t.trace_id == "tr-mock-degraded-schema-002")
    assert t2.is_error
    assert t2.steps[0].tool_calls[0].is_error
    assert "SyntaxError" in (t2.steps[0].tool_calls[0].error_message or "")
