"""Unit tests for FlywheelReporter."""

from bq_flywheel_agent.clustering.failure_analyzer import GEAPFailureClusterAnalyzer
from bq_flywheel_agent.evaluator.engine import RubricEvaluator
from bq_flywheel_agent.ingester.bigquery import BQTraceIngester
from bq_flywheel_agent.parser.span_tree import TrajectoryParser
from bq_flywheel_agent.reporter.feedback_generator import FlywheelReporter


def test_flywheel_reporter_markdown_and_json():
    ingester = BQTraceIngester()
    mock_spans = ingester.generate_mock_spans()
    trajectories = TrajectoryParser.parse_spans(mock_spans)

    evaluator = RubricEvaluator()
    eval_results = evaluator.evaluate_batch(trajectories)

    analyzer = GEAPFailureClusterAnalyzer()
    clusters = analyzer.analyze_failures(eval_results, trajectories)

    reporter = FlywheelReporter()
    report = reporter.build_report(eval_results, clusters)

    assert report.total_traces_analyzed == 3
    assert report.degraded_traces_count > 0

    markdown = reporter.render_markdown(report)
    assert "# BQ Flywheel Evaluation & Optimization Report" in markdown
    assert "GEAP Failure Clusters" in markdown

    json_str = reporter.render_json(report)
    assert '"report_id":' in json_str
    assert '"failure_clusters":' in json_str
