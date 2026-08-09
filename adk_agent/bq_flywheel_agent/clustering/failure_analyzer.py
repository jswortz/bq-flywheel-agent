"""GEAP Failure Cluster Analyzer for categorizing degraded trace trajectories.

Implements the GEAP "Automatic Loss Analysis" capability: each degraded trajectory is
classified into a predefined loss pattern under a GEAP taxonomy category by inspecting its
real tool errors and execution signature, then grouped into a semantic cluster. This
deterministic path (repeatable, variance = 0) is the flywheel's default at this data scale.

Google also ships the managed API `client.evals.generate_loss_clusters`
(`vertexai._genai.evals`, `google-cloud-aiplatform`) — experimental and `global`-region only —
which returns a service-generated loss taxonomy from a `multi_turn_task_success_v1` autorater
pass over multi-turn AgentData. The deterministic path is the default here for reproducibility
and offline runs; the managed API is available as an opt-in (see `evaluator/loss_analysis.py`).
"""

import logging

from bq_flywheel_agent.clustering.taxonomy import (
    HALLUCINATION_KEYWORDS,
    LOSS_GROUNDING,
    LOSS_HALLUCINATION_OF_ACTION,
    LOSS_SLA_EFFICIENCY,
    LOSS_TOOL_FAILURE,
    SCHEMA_KEYWORDS,
    TAXONOMY_ID,
    TIMEOUT_KEYWORDS,
    TITLE_GROUNDING,
    TITLE_HALLUCINATED_ARGS,
    TITLE_RETRY_LOOP,
    TITLE_SCHEMA_VIOLATION,
    TITLE_SLA_BREACH,
    TITLE_TOOL_ERROR,
)
from bq_flywheel_agent.models import (
    EvaluationResult,
    FailureCategory,
    FailureCluster,
    TraceTrajectory,
)

logger = logging.getLogger(__name__)

# Classification output: (category, title, loss_pattern, root_cause, failure_mode)
Classification = tuple[FailureCategory, str, str, str, str]


class GEAPFailureClusterAnalyzer:
    """Groups degraded or failing execution trajectories into GEAP Failure Clusters."""

    def analyze_failures(
        self,
        eval_results: list[EvaluationResult],
        trajectories: list[TraceTrajectory],
    ) -> list[FailureCluster]:
        """Analyzes degraded traces and groups them into semantic failure clusters."""
        traj_map = {t.trace_id: t for t in trajectories}
        degraded = [res for res in eval_results if res.is_degraded]

        if not degraded:
            return []

        # Bucket by (category, loss_pattern, title) so distinct failure modes stay separate.
        clusters_map: dict[str, dict] = {}

        for res in degraded:
            traj = traj_map.get(res.trace_id)
            category, title, loss_pattern, root_cause, failure_mode = self._classify_failure(
                res, traj
            )

            cluster_key = f"{category.value}::{loss_pattern}::{title}"
            if cluster_key not in clusters_map:
                clusters_map[cluster_key] = {
                    "category": category,
                    "title": title,
                    "loss_pattern": loss_pattern,
                    "root_cause": root_cause,
                    "failure_mode": failure_mode,
                    "exemplar_trace_ids": [],
                    "frequency": 0,
                }

            clusters_map[cluster_key]["frequency"] += 1
            if len(clusters_map[cluster_key]["exemplar_trace_ids"]) < 5:
                clusters_map[cluster_key]["exemplar_trace_ids"].append(res.trace_id)

        # Build FailureCluster models, ordered by frequency (most common first).
        ordered = sorted(clusters_map.values(), key=lambda c: c["frequency"], reverse=True)
        clusters: list[FailureCluster] = []
        for idx, c_data in enumerate(ordered, start=1):
            clusters.append(
                FailureCluster(
                    cluster_id=f"FC-{idx:02d}",
                    category=c_data["category"],
                    title=c_data["title"],
                    root_cause=c_data["root_cause"],
                    frequency=c_data["frequency"],
                    exemplar_trace_ids=c_data["exemplar_trace_ids"],
                    failure_mode=c_data["failure_mode"],
                    loss_pattern=c_data["loss_pattern"],
                    taxonomy=TAXONOMY_ID,
                )
            )

        return clusters

    def _classify_failure(
        self, eval_res: EvaluationResult, traj: TraceTrajectory | None
    ) -> Classification:
        """Classifies a degraded result into a GEAP category + loss pattern.

        Inspects the trajectory's real tool errors and execution signature (rather than a
        single generic metric mode) so schema violations, hallucinated arguments, and retry
        loops land in distinct clusters. Ordering matters: tool-error subclassification runs
        BEFORE the SLA-only path because schema/hallucinate traces also breach the SLA.
        """
        tool_calls = []
        if traj is not None:
            tool_calls = [tc for step in traj.steps for tc in step.tool_calls]
        errored = [tc for tc in tool_calls if tc.is_error]
        tool_names = [tc.tool_name for tc in tool_calls]
        # No size gate: real & mock loop traces have exactly 2 identical calls.
        has_duplicate = len(tool_names) != len(set(tool_names))

        sla_metrics = [m for m in eval_res.metric_scores if m.metric_name == "geap_tour_sla_bounds"]
        sla_breached = bool(sla_metrics) and sla_metrics[0].score < 0.7

        # Combined lowercased error text (tool errors + span status description).
        parts = [tc.error_message for tc in errored if tc.error_message]
        if traj is not None and traj.status_description:
            parts.append(traj.status_description)
        blob = " ".join(parts).lower()
        is_timeout = any(k in blob for k in TIMEOUT_KEYWORDS)

        first_err = errored[0] if errored else None

        def _root_cause(fallback: str) -> str:
            if first_err is not None:
                return f"Tool '{first_err.tool_name}' failed: {first_err.error_message}"
            return fallback

        # 1. Control-flow retry loop / tool-service timeout.
        if has_duplicate or is_timeout:
            return (
                FailureCategory.TOOL_QUALITY,
                TITLE_RETRY_LOOP,
                LOSS_TOOL_FAILURE,
                _root_cause("Agent repeatedly retried a failing tool call."),
                "Tool Service Timeout / Retry Loop",
            )

        # 2. Tool-argument schema violation.
        if first_err is not None and any(k in blob for k in SCHEMA_KEYWORDS):
            return (
                FailureCategory.TOOL_CALLING,
                TITLE_SCHEMA_VIOLATION,
                LOSS_TOOL_FAILURE,
                _root_cause("Tool invoked with a schema-invalid argument."),
                "Schema Mismatch",
            )

        # 3. Hallucinated tool arguments.
        if first_err is not None and any(k in blob for k in HALLUCINATION_KEYWORDS):
            return (
                FailureCategory.HALLUCINATION,
                TITLE_HALLUCINATED_ARGS,
                LOSS_HALLUCINATION_OF_ACTION,
                _root_cause("Tool invoked with a hallucinated / non-existent argument."),
                "Hallucinated Arguments",
            )

        # 4. Generic tool execution error.
        if first_err is not None:
            return (
                FailureCategory.TOOL_CALLING,
                TITLE_TOOL_ERROR,
                LOSS_TOOL_FAILURE,
                _root_cause("Tool execution returned an error."),
                "Tool Execution Error",
            )

        # 5. SLA-only breach (no tool error).
        if sla_breached:
            return (
                FailureCategory.INSTRUCTION_FOLLOWING,
                TITLE_SLA_BREACH,
                LOSS_SLA_EFFICIENCY,
                sla_metrics[0].reasoning,
                "SLA Target Breached",
            )

        # 6. Grounding / goal-completion fallback.
        failed_modes = [m.failure_mode for m in eval_res.metric_scores if m.failure_mode]
        return (
            FailureCategory.TOOL_OUTPUT_HANDLING,
            TITLE_GROUNDING,
            LOSS_GROUNDING,
            "Agent response did not satisfy complete query intent or failed grounding checks.",
            failed_modes[0] if failed_modes else "Grounding Violation",
        )
