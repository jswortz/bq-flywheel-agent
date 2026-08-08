"""Flywheel analysis tool for the Gemini Enterprise agent.

Runs the BQ Flywheel pipeline over the coordinator's OpenTelemetry traces and returns a
compact, GEAP-taxonomy failure-cluster summary the agent renders as an A2UI dashboard.
Falls back to the packaged snapshot of the latest real-data report if live BigQuery access
is unavailable at runtime, so the agent always has real cluster data to show.
"""

import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

_SNAPSHOT = Path(__file__).parent / "flywheel_report_snapshot.json"


def _summarize(report: dict) -> dict:
    """Compact the full FlywheelReport into a UI-friendly summary."""
    return {
        "source": report.get("_source", "unknown"),
        "geap_instance_id": report.get("geap_instance_id", ""),
        "total_traces_analyzed": report.get("total_traces_analyzed", 0),
        "degraded_traces_count": report.get("degraded_traces_count", 0),
        "average_composite_score": report.get("average_composite_score", 0.0),
        "failure_clusters": [
            {
                "cluster_id": c.get("cluster_id"),
                "title": c.get("title"),
                "category": c.get("category"),
                "loss_pattern": c.get("loss_pattern"),
                "taxonomy": c.get("taxonomy"),
                "frequency": c.get("frequency"),
                "failure_mode": c.get("failure_mode"),
                "root_cause": c.get("root_cause"),
                "exemplar_trace_ids": c.get("exemplar_trace_ids", []),
            }
            for c in report.get("failure_clusters", [])
        ],
        "recommendations": [
            {
                "cluster_id": r.get("cluster_id"),
                "title": r.get("title"),
                "action_type": r.get("action_type"),
                "suggested_patch": r.get("suggested_patch"),
            }
            for r in report.get("recommendations", [])
        ],
    }


def _load_snapshot() -> dict:
    data = json.loads(_SNAPSHOT.read_text())
    data["_source"] = "packaged snapshot (latest flywheel report)"
    return data


def analyze_failure_clusters() -> dict:
    """Analyze the geap-tour coordinator's failures and return GEAP failure clusters.

    Queries the coordinator's OpenTelemetry traces in BigQuery, scores each trajectory
    against the geap_tour rubrics, and groups failures into GEAP semantic failure clusters
    (taxonomy multi_turn_task_success_v1) with root causes and recommended fixes.

    Returns:
        A summary dict with total/degraded trace counts, average composite score, the list
        of failure_clusters (id, title, category, loss_pattern, frequency, root_cause,
        exemplars), and per-cluster recommendations.
    """
    try:
        from bq_flywheel_agent.clustering import GEAPFailureClusterAnalyzer
        from bq_flywheel_agent.config import settings
        from bq_flywheel_agent.evaluator import RubricEvaluator
        from bq_flywheel_agent.ingester import BQTraceIngester
        from bq_flywheel_agent.parser import TrajectoryParser
        from bq_flywheel_agent.reporter import FlywheelReporter

        raw_spans = BQTraceIngester(cfg=settings).fetch_raw_spans(hours=None)
        trajectories = TrajectoryParser.parse_spans(raw_spans)
        # Deterministic heuristic scoring keeps the interactive response fast.
        eval_results = RubricEvaluator(cfg=settings).evaluate_batch(trajectories)
        clusters = GEAPFailureClusterAnalyzer().analyze_failures(eval_results, trajectories)
        report = FlywheelReporter(cfg=settings).build_report(eval_results, clusters).model_dump(
            mode="json"
        )
        report["_source"] = "live BigQuery (geap_telemetry.otel_spans_v1)"
        logger.info("Flywheel live analysis produced %d clusters.", len(clusters))
        return _summarize(report)
    except Exception as e:
        logger.warning("Live BigQuery analysis unavailable (%s); using packaged snapshot.", e)
        return _summarize(_load_snapshot())


def get_remediation_and_jira_prompts() -> dict:
    """Per-cluster coordinator config patches + copy/paste-ready Jira-creation prompts.

    Use this when the user asks to remediate, fix the coordinator, or create Jira issues/tickets.

    Returns a dict with ``items``, one per failure cluster, each containing:
      - cluster_id, category, config_type
        (PROMPT_REFINEMENT | TOOL_SCHEMA_PATCH | FALLBACK_RULE),
      - target_component (geap-tour-coordinator),
      - coordinator_config_patch: the exact prompt/tool config to apply to the coordinator,
      - jira_creation_prompt: paste this verbatim into a Gemini Enterprise session that has the
        jira-federated Jira connector; its create_issue action files the issue.
    """
    try:
        from app.jira import build_tickets, ge_creation_prompt
        from app.report_data import load_report

        report = load_report()
        items = [
            {
                "cluster_id": t["cluster_id"],
                "category": t["category"],
                "config_type": t["action_type"],
                "target_component": t["component"],
                "coordinator_config_patch": t["remediation"],
                "jira_creation_prompt": ge_creation_prompt(t),
            }
            for t in build_tickets(report)
        ]
        return {
            "count": len(items),
            "items": items,
            "how_to_use": (
                "Paste each jira_creation_prompt into a Gemini Enterprise session that has the "
                "jira-federated Jira connector (its create_issue action files the issue). Apply "
                "each coordinator_config_patch to the geap-tour-coordinator."
            ),
        }
    except Exception as e:  # pragma: no cover
        logger.warning("Could not build remediation/Jira prompts: %s", e)
        return {"count": 0, "items": [], "error": str(e)}
