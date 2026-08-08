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

    # Verify category assignments align with the GEAP multi_turn_task_success_v1 taxonomy
    geap_categories = {
        "Hallucination",
        "Instruction Following",
        "Tool Calling",
        "Tool Output Handling",
        "Tool Quality",
    }
    categories = [c.category.value for c in clusters]
    assert all(cat in geap_categories for cat in categories)
    # Every cluster carries a GEAP loss pattern + taxonomy id
    assert all(c.loss_pattern for c in clusters)
    assert all(c.taxonomy == "multi_turn_task_success_v1" for c in clusters)
