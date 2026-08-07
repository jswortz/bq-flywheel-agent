"""Unit tests for GEAPFailureClusterAnalyzer."""

from bq_flywheel_agent.clustering.failure_analyzer import GEAPFailureClusterAnalyzer
from bq_flywheel_agent.evaluator.engine import RubricEvaluator
from bq_flywheel_agent.ingester.bigquery import BQTraceIngester
from bq_flywheel_agent.parser.span_tree import TrajectoryParser


def test_failure_clustering():
    ingester = BQTraceIngester()
    mock_spans = ingester.generate_mock_spans()
    trajectories = TrajectoryParser.parse_spans(mock_spans)

    evaluator = RubricEvaluator()
    eval_results = evaluator.evaluate_batch(trajectories)

    analyzer = GEAPFailureClusterAnalyzer()
    clusters = analyzer.analyze_failures(eval_results, trajectories)

    assert len(clusters) > 0
    c_ids = [c.cluster_id for c in clusters]
    assert "FC-01" in c_ids

    # Verify category assignments
    categories = [c.category.value for c in clusters]
    assert any(
        cat in categories
        for cat in [
            "Tool Integration Failures",
            "Control Flow Failures",
            "Context & Model Failures",
        ]
    )
