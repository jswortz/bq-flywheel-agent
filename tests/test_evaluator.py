"""Unit tests for RubricEvaluator and custom telemetry metrics."""

from bq_flywheel_agent.evaluator.engine import RubricEvaluator
from bq_flywheel_agent.evaluator.metrics import evaluate_sla_bounds, evaluate_tool_accuracy
from bq_flywheel_agent.ingester.bigquery import BQTraceIngester
from bq_flywheel_agent.parser.span_tree import TrajectoryParser


def test_tool_accuracy_metric():
    ingester = BQTraceIngester()
    mock_spans = ingester.generate_mock_spans()
    trajectories = TrajectoryParser.parse_spans(mock_spans)

    t_success = next(t for t in trajectories if t.trace_id == "tr-mock-success-001")
    res_success = evaluate_tool_accuracy(t_success)
    assert res_success.score == 1.0

    t_err = next(t for t in trajectories if t.trace_id == "tr-mock-degraded-schema-002")
    res_err = evaluate_tool_accuracy(t_err)
    assert res_err.score == 0.0
    assert "Tool Execution Error" in (res_err.failure_mode or "")


def test_sla_bounds_metric():
    ingester = BQTraceIngester()
    mock_spans = ingester.generate_mock_spans()
    trajectories = TrajectoryParser.parse_spans(mock_spans)

    t_fast = next(t for t in trajectories if t.trace_id == "tr-mock-success-001")
    res_fast = evaluate_sla_bounds(t_fast, target_sla_ms=5000.0)
    assert res_fast.score == 1.0

    t_slow = next(t for t in trajectories if t.trace_id == "tr-mock-degraded-loop-003")
    res_slow = evaluate_sla_bounds(t_slow, target_sla_ms=5000.0)
    assert res_slow.score < 1.0
    assert res_slow.failure_mode == "SLA Target Breached"


def test_rubric_evaluator_engine():
    evaluator = RubricEvaluator()
    ingester = BQTraceIngester()
    mock_spans = ingester.generate_mock_spans()
    trajectories = TrajectoryParser.parse_spans(mock_spans)

    results = evaluator.evaluate_batch(trajectories)
    assert len(results) == 3

    r_success = next(r for r in results if r.trace_id == "tr-mock-success-001")
    assert not r_success.is_degraded
    assert r_success.composite_score >= 0.85

    r_degraded = next(r for r in results if r.trace_id == "tr-mock-degraded-schema-002")
    assert r_degraded.is_degraded


def test_smart_sampling():
    evaluator = RubricEvaluator()
    ingester = BQTraceIngester()
    mock_spans = ingester.generate_mock_spans()
    trajectories = TrajectoryParser.parse_spans(mock_spans)

    # 100% sampling
    results_all = evaluator.evaluate_batch(trajectories, sampling_rate=1.0)
    assert len(results_all) == 3

    # Error traces are always included even with 0.0 sampling rate
    results_sampled = evaluator.evaluate_batch(trajectories, sampling_rate=0.0)
    assert any(r.is_degraded for r in results_sampled)
