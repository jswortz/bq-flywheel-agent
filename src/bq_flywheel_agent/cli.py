"""CLI Interface for BQ Flywheel Agent service."""

import argparse
import logging
import sys
from pathlib import Path

from bq_flywheel_agent.clustering import GEAPFailureClusterAnalyzer
from bq_flywheel_agent.config import settings
from bq_flywheel_agent.evaluator import RubricEvaluator, build_genai_client
from bq_flywheel_agent.ingester import BQTraceIngester
from bq_flywheel_agent.parser import TrajectoryParser
from bq_flywheel_agent.reporter import FlywheelReporter

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("bq_flywheel_agent.cli")


def main() -> None:
    """Main CLI entry point for trace ingestion, rubric evaluation, and failure clustering."""
    parser = argparse.ArgumentParser(
        prog="bq-flywheel",
        description="BQ Flywheel Agent on GEAP Agent Runtime",
    )
    subparsers = parser.add_subparsers(dest="command", help="Subcommand to execute")

    run_parser = subparsers.add_parser("run", help="Run telemetry trace evaluation flywheel")
    run_parser.add_argument(
        "--mock",
        action="store_true",
        help="Use synthetic mock traces for local offline execution",
    )
    run_parser.add_argument(
        "--hours",
        type=float,
        default=24.0,
        help="Target time window back in hours (default: 24.0)",
    )
    run_parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Maximum raw trace limit to pull (default: 100)",
    )
    run_parser.add_argument(
        "--output-dir",
        type=str,
        default=".",
        help="Output directory to save Markdown/JSON reports (default: current directory)",
    )
    run_parser.add_argument(
        "--export-json",
        action="store_true",
        help="Also export structured JSON report artifact",
    )
    run_parser.add_argument(
        "--all-time",
        action="store_true",
        help="Ignore the --hours time window and analyze all traces for the agent",
    )
    run_parser.add_argument(
        "--no-llm",
        action="store_true",
        help="Disable the Gemini LLM-as-a-judge; use deterministic heuristic scoring only",
    )
    run_parser.add_argument(
        "--use-vertex-loss-analysis",
        action="store_true",
        help=(
            "Cluster failures with the managed Vertex API client.evals.generate_loss_clusters "
            "(experimental, global region, billable) instead of the deterministic clusterer. "
            "Falls back to the deterministic path if the API/dependency is unavailable."
        ),
    )
    run_parser.add_argument(
        "--no-loss-cache",
        action="store_true",
        help=(
            "Force a fresh Vertex loss-analysis run, ignoring the on-disk cache "
            "(.flywheel_cache/); by default results are cached by cohort content."
        ),
    )

    args = parser.parse_args()

    # If no subcommand provided, default to 'run'
    if not args.command:
        args = parser.parse_args(["run", *sys.argv[1:]])

    output_path = Path(args.output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    logger.info("Initializing BQ Flywheel Agent components...")
    ingester = BQTraceIngester(cfg=settings)

    # Build the Gemini LLM-as-a-judge only for real runs. Mock runs and --no-llm stay
    # fully offline/deterministic so unit tests never hit Vertex even on an ADC-authed host.
    genai_client = None
    if not args.mock and not args.no_llm:
        genai_client = build_genai_client(settings)
    evaluator = RubricEvaluator(cfg=settings, genai_client=genai_client)
    cluster_analyzer = GEAPFailureClusterAnalyzer()
    reporter = FlywheelReporter(cfg=settings)

    if args.mock:
        logger.info("Running in MOCK mode with synthetic trace data cohort...")
        raw_spans = ingester.generate_mock_spans(cohort_size=5)
    else:
        window = "all-time" if args.all_time else f"last {args.hours}h"
        logger.info(
            f"Querying BQ table `{settings.full_table_id}` for "
            f"`{settings.target_agent_name}` ({window})..."
        )
        try:
            raw_spans = ingester.fetch_raw_spans(
                hours=None if args.all_time else args.hours, limit=args.limit
            )
        except Exception as e:
            # Never silently fake a "real data" report — fail loudly instead.
            logger.error(f"BigQuery ingestion failed: {e}")
            logger.error("Aborting. Use --mock to run against synthetic data offline.")
            sys.exit(1)

    logger.info(f"Ingested {len(raw_spans)} raw OpenTelemetry spans.")

    # Reconstruct trajectories
    trajectories = TrajectoryParser.parse_spans(raw_spans)
    logger.info(f"Reconstructed {len(trajectories)} canonical TraceTrajectory trees.")

    # Evaluate rubrics
    eval_results = evaluator.evaluate_batch(trajectories)
    degraded_count = sum(1 for r in eval_results if r.is_degraded)
    logger.info(f"Evaluated {len(eval_results)} trajectories ({degraded_count} degraded).")

    # Analyze failure clusters. Default = deterministic clusterer. With --use-vertex-loss-analysis,
    # use the managed GEAP API (client.evals.generate_loss_clusters), falling back to deterministic
    # if the API/dependency is unavailable or returns nothing.
    clusters = []
    if args.use_vertex_loss_analysis and not args.mock:
        from bq_flywheel_agent.evaluator.loss_analysis import (
            build_loss_analysis_client,
            generate_failure_clusters,
        )

        loss_client = build_loss_analysis_client(settings)
        if loss_client is not None:
            clusters = generate_failure_clusters(
                loss_client,
                eval_results,
                trajectories,
                settings,
                use_cache=not args.no_loss_cache,
            )
            if clusters:
                logger.info("Used managed Vertex generate_loss_clusters API.")
            else:
                logger.warning("Vertex loss analysis returned no clusters; using deterministic.")
    if not clusters:
        clusters = cluster_analyzer.analyze_failures(eval_results, trajectories)
    logger.info(f"Categorized into {len(clusters)} GEAP Failure Clusters.")

    # Build & export report
    report = reporter.build_report(eval_results, clusters)
    markdown_content = reporter.render_markdown(report)

    md_file = output_path / "flywheel_evaluation_report.md"
    md_file.write_text(markdown_content, encoding="utf-8")
    logger.info(f"Exported Markdown evaluation report to: {md_file.resolve()}")

    if args.export_json:
        json_content = reporter.render_json(report)
        json_file = output_path / "flywheel_evaluation_report.json"
        json_file.write_text(json_content, encoding="utf-8")
        logger.info(f"Exported JSON evaluation report to: {json_file.resolve()}")

    print("\n" + "=" * 60)
    print(markdown_content)
    print("=" * 60 + "\n")


if __name__ == "__main__":
    main()
