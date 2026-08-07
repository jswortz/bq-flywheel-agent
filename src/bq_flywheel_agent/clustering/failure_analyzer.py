"""GEAP Failure Cluster Analyzer for categorizing degraded trace trajectories."""

import logging
from typing import Any

from bq_flywheel_agent.models import (
    EvaluationResult,
    FailureCategory,
    FailureCluster,
    TraceTrajectory,
)

logger = logging.getLogger(__name__)


class GEAPFailureClusterAnalyzer:
    """Groups degraded or failing execution trajectories into GEAP Failure Clusters."""

    def analyze_failures(
        self,
        eval_results: list[EvaluationResult],
        trajectories: list[TraceTrajectory],
    ) -> list[FailureCluster]:
        """Analyzes degraded traces and groups them into failure clusters."""
        traj_map = {t.trace_id: t for t in trajectories}
        degraded = [res for res in eval_results if res.is_degraded]

        if not degraded:
            return []

        # Cluster bucket mapping: category -> title -> list of trace IDs & details
        clusters_map: dict[str, dict[str, Any]] = {}

        for res in degraded:
            traj = traj_map.get(res.trace_id)
            category, title, root_cause, failure_mode = self._classify_failure(res, traj)

            cluster_key = f"{category.value}::{title}"
            if cluster_key not in clusters_map:
                clusters_map[cluster_key] = {
                    "category": category,
                    "title": title,
                    "root_cause": root_cause,
                    "failure_mode": failure_mode,
                    "exemplar_trace_ids": [],
                    "frequency": 0,
                }

            clusters_map[cluster_key]["frequency"] += 1
            if len(clusters_map[cluster_key]["exemplar_trace_ids"]) < 5:
                clusters_map[cluster_key]["exemplar_trace_ids"].append(res.trace_id)

        # Build list of FailureCluster models
        clusters: list[FailureCluster] = []
        for idx, (c_key, c_data) in enumerate(clusters_map.items(), start=1):
            clusters.append(
                FailureCluster(
                    cluster_id=f"FC-{idx:02d}",
                    category=c_data["category"],
                    title=c_data["title"],
                    root_cause=c_data["root_cause"],
                    frequency=c_data["frequency"],
                    exemplar_trace_ids=c_data["exemplar_trace_ids"],
                    failure_mode=c_data["failure_mode"],
                )
            )

        return clusters

    def _classify_failure(
        self, eval_res: EvaluationResult, traj: TraceTrajectory | None
    ) -> tuple[FailureCategory, str, str, str]:
        """Classifies a degraded result into failure category, title, and root cause."""
        # Check metric failure modes first
        failed_modes = [
            m.failure_mode for m in eval_res.metric_scores if m.failure_mode is not None
        ]
        tool_metrics = [
            m for m in eval_res.metric_scores if m.metric_name == "geap_tour_tool_accuracy"
        ]
        sla_metrics = [m for m in eval_res.metric_scores if m.metric_name == "geap_tour_sla_bounds"]

        if tool_metrics and tool_metrics[0].score < 0.7:
            mode = tool_metrics[0].failure_mode or "Schema Mismatch / Tool Error"
            if "Retry" in mode:
                return (
                    FailureCategory.CONTROL_FLOW,
                    "Tool Retry Loop & Self-Correction Overhead",
                    "Agent repeatedly called the same tool in an attempt to recover from error.",
                    mode,
                )
            return (
                FailureCategory.TOOL_INTEGRATION,
                "Tool Parameter Schema Violation or Tool Failure",
                tool_metrics[0].reasoning,
                mode,
            )

        if sla_metrics and sla_metrics[0].score < 0.7:
            mode = sla_metrics[0].failure_mode or "SLA Target Breached"
            return (
                FailureCategory.CONTROL_FLOW,
                "SLA Target Latency Exceeded",
                sla_metrics[0].reasoning,
                mode,
            )

        # Check trajectory details
        if traj:
            if traj.is_error:
                return (
                    FailureCategory.TOOL_INTEGRATION,
                    "Span Execution Error",
                    traj.status_description or "Span marked with ERROR status code.",
                    "Span Error",
                )
            if len(traj.steps) > 5:
                return (
                    FailureCategory.CONTROL_FLOW,
                    "Infinite Reasoning Loop",
                    f"Trajectory executed {len(traj.steps)} steps exceeding reasonable bounds.",
                    "Reasoning Loop",
                )

        mode_str = failed_modes[0] if failed_modes else "Grounding Violation"
        return (
            FailureCategory.CONTEXT_MODEL,
            "Reasoning Grounding & Goal Completion Violation",
            "Agent response did not satisfy complete query intent or failed grounding checks.",
            mode_str,
        )
