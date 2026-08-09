"""Flywheel Reporter for generating optimization recommendations and markdown feedback reports."""

import json
from datetime import datetime

from bq_flywheel_agent.clustering.taxonomy import (
    TITLE_GROUNDING,
    TITLE_HALLUCINATED_ARGS,
    TITLE_RETRY_LOOP,
    TITLE_SCHEMA_VIOLATION,
    TITLE_SLA_BREACH,
    TITLE_TOOL_ERROR,
)
from bq_flywheel_agent.config import Settings, settings
from bq_flywheel_agent.models import (
    ActionType,
    EvaluationResult,
    FailureCluster,
    FlywheelReport,
    OptimizationRecommendation,
)

# Per-cluster remediation templates keyed by the shared cluster title constants
# (title strings come from clustering.taxonomy — single source of truth, no drift).
_REMEDIATION: dict[str, tuple[ActionType, str, str]] = {
    TITLE_SCHEMA_VIOLATION: (
        ActionType.TOOL_SCHEMA_PATCH,
        "Fix Tool Argument Schema Handling",
        "```python\n"
        "# Coordinator tool: quote/escape special-character identifiers before calling\n"
        "@tool\n"
        "def execute_bq_query(query: str) -> str:\n"
        '    """Execute BigQuery SQL. Quote column identifiers containing hyphens or\n'
        '    reserved words with backticks, e.g. `revenue-usd`."""\n'
        "```",
    ),
    TITLE_HALLUCINATED_ARGS: (
        ActionType.PROMPT_REFINEMENT,
        "Constrain Tool Parameters to Prevent Hallucinated Arguments",
        "```markdown\n"
        "### System Instruction Addition\n"
        "- Call each tool with ONLY the parameters documented in its schema.\n"
        "- Never invent parameters (e.g. `deep_regex_scan`, `segment_filter_override`).\n"
        "- If a capability is unavailable, tell the user instead of guessing an argument.\n"
        "```",
    ),
    TITLE_RETRY_LOOP: (
        ActionType.FALLBACK_RULE,
        "Add Retry Backoff & Circuit Breaker for Tool Timeouts",
        "```markdown\n"
        "### Fallback Rule\n"
        "- On tool timeout/5xx (e.g. 503/504), retry at most once with exponential backoff.\n"
        "- Do NOT re-issue the identical call repeatedly; trip a circuit breaker after 2 fails.\n"
        "- Surface a clear degraded-service message to the user instead of looping.\n"
        "```",
    ),
    TITLE_TOOL_ERROR: (
        ActionType.TOOL_SCHEMA_PATCH,
        "Validate Tool Arguments Before Invocation",
        "```markdown\n"
        "### Tool Guardrail\n"
        "Validate required arguments and types before calling the tool; on error, report\n"
        "the failure to the user rather than proceeding with an incomplete result.\n"
        "```",
    ),
    TITLE_SLA_BREACH: (
        ActionType.PROMPT_REFINEMENT,
        "Reduce Multi-Step Reasoning Overhead",
        "```markdown\n"
        "### System Instruction Addition\n"
        "- Prefer direct tool calls; avoid redundant reasoning loops and re-planning.\n"
        "- Keep trajectories within the latency SLA target.\n"
        "```",
    ),
    TITLE_GROUNDING: (
        ActionType.FALLBACK_RULE,
        "Add Grounding Rule for Goal Completion",
        "```markdown\n"
        "### Grounding Rule\n"
        "Derive the final response strictly from tool outputs and user context.\n"
        "If required data is missing, state assumptions rather than fabricating facts.\n"
        "```",
    ),
}


class FlywheelReporter:
    """Produces structured optimization recommendations and Markdown evaluation reports."""

    def __init__(self, cfg: Settings | None = None):
        self.cfg = cfg or settings

    def generate_recommendations(
        self, clusters: list[FailureCluster]
    ) -> list[OptimizationRecommendation]:
        """Generates a specific optimization recommendation per failure cluster.

        Each cluster's title selects a targeted remediation (schema quoting fix,
        hallucinated-argument guardrail, retry/backoff + circuit breaker, etc.) from the
        shared taxonomy-keyed template table, so the patch matches the actual failure mode.
        """
        recs: list[OptimizationRecommendation] = []
        default = (
            ActionType.PROMPT_REFINEMENT,
            "Refine Coordinator Instruction",
            "```markdown\n### System Instruction Addition\nAddress the failure mode above.\n```",
        )

        for idx, cluster in enumerate(clusters, start=1):
            action_type, title_prefix, patch = _REMEDIATION.get(cluster.title, default)
            recs.append(
                OptimizationRecommendation(
                    recommendation_id=f"REC-{idx:02d}",
                    target_component=self.cfg.target_agent_name,
                    cluster_id=cluster.cluster_id,
                    title=f"{title_prefix} ({cluster.title})",
                    action_type=action_type,
                    description=(
                        f"Cluster {cluster.cluster_id} [{cluster.category.value} / "
                        f"{cluster.loss_pattern}] — {cluster.frequency} occurrence(s). "
                        f"Root cause: {cluster.root_cause}"
                    ),
                    suggested_patch=patch,
                )
            )

        return recs

    def build_report(
        self,
        eval_results: list[EvaluationResult],
        clusters: list[FailureCluster],
    ) -> FlywheelReport:
        """Builds a canonical FlywheelReport data model."""
        recs = self.generate_recommendations(clusters)
        total = len(eval_results)
        degraded_count = sum(1 for r in eval_results if r.is_degraded)
        avg_score = sum(r.composite_score for r in eval_results) / total if total > 0 else 0.0

        return FlywheelReport(
            report_id=f"RPT-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
            timestamp=datetime.now().isoformat(),
            geap_instance_id=self.cfg.geap_instance_id,
            total_traces_analyzed=total,
            degraded_traces_count=degraded_count,
            average_composite_score=round(avg_score, 3),
            evaluation_results=eval_results,
            failure_clusters=clusters,
            recommendations=recs,
        )

    def _render_metric_summary(self, report: FlywheelReport) -> list[str]:
        """Per-rubric mean score + pass rate (GEAP adaptive-rubric style summary)."""
        pass_threshold = 0.7
        agg: dict[str, list[float]] = {}
        for res in report.evaluation_results:
            for m in res.metric_scores:
                agg.setdefault(m.metric_name, []).append(m.score)

        if not agg:
            return []

        lines = [
            "### Rubric Metric Summary",
            "",
            "| Metric | Mean Score | Pass Rate (≥ 0.70) |",
            "| :--- | :---: | :---: |",
        ]
        for name in sorted(agg):
            scores = agg[name]
            mean = sum(scores) / len(scores)
            pass_rate = sum(1 for s in scores if s >= pass_threshold) / len(scores)
            lines.append(f"| `{name}` | {mean:.3f} | {pass_rate:.0%} |")
        lines.append("")
        return lines

    def _render_loss_analysis(self, cluster: FailureCluster) -> list[str]:
        """Render the full managed GEAP Automatic Loss Analysis detail for a cluster, if present."""
        la = cluster.loss_analysis
        if not la:
            return []
        lines = [
            "  **GEAP Automatic Loss Analysis** "
            f"(`{la.get('l1_category', '')}` → `{la.get('l2_category', '')}`):",
            f"  > {la.get('description', '')}",
        ]
        for ex in la.get("examples", []):
            for fr in ex.get("failed_rubrics", []):
                rubric = fr.get("rubric", "") or fr.get("rubric_id", "")
                lines.append(f"  - _{rubric}_ — {fr.get('classification_rationale', '')}")
        lines.append("")
        return lines

    def render_markdown(self, report: FlywheelReport) -> str:
        """Renders the FlywheelReport into GitHub Flavored Markdown format."""
        health = "🟢 HEALTHY" if report.degraded_traces_count == 0 else "⚠️ ACTION REQUIRED"
        md_lines = [
            "# BQ Flywheel Evaluation & Optimization Report",
            "",
            f"**Report ID:** `{report.report_id}`  ",
            f"**Timestamp:** `{report.timestamp}`  ",
            f"**GEAP Instance ID:** `{report.geap_instance_id}`  ",
            "",
            "## 1. Cohort Executive Summary",
            "",
            "| Metric | Value |",
            "| :--- | :--- |",
            f"| **Total Traces Analyzed** | {report.total_traces_analyzed} |",
            f"| **Degraded / Failed Traces** | {report.degraded_traces_count} |",
            f"| **Average Composite Score** | **{report.average_composite_score:.3f}** / 1.000 |",
            f"| **Overall Cohort Health** | {health} |",
            "",
        ]

        md_lines.extend(self._render_metric_summary(report))

        md_lines.extend(
            [
                "---",
                "",
                "## 2. GEAP Failure Clusters",
                "",
            ]
        )

        if not report.failure_clusters:
            md_lines.append("No degraded execution trajectories were detected in this cohort.")
        else:
            for cluster in report.failure_clusters:
                exemplars = ", ".join(f"`{tid}`" for tid in cluster.exemplar_trace_ids)
                md_lines.extend(
                    [
                        f"### {cluster.cluster_id}: {cluster.title}",
                        f"* **Category:** `{cluster.category.value}`",
                        f"* **Loss Pattern:** `{cluster.loss_pattern}`",
                        f"* **Taxonomy:** `{cluster.taxonomy}`",
                        f"* **Frequency:** {cluster.frequency} occurrence(s)",
                        f"* **Failure Mode:** `{cluster.failure_mode}`",
                        f"* **Root Cause:** {cluster.root_cause}",
                        f"* **Exemplar Trace IDs:** {exemplars}",
                        "",
                    ]
                )
                md_lines.extend(self._render_loss_analysis(cluster))

        md_lines.extend(
            [
                "---",
                "",
                "## 3. Recommended Optimization Patches",
                "",
            ]
        )

        if not report.recommendations:
            md_lines.append("No prompt or tool signature patches are required at this time.")
        else:
            for rec in report.recommendations:
                md_lines.extend(
                    [
                        f"### {rec.recommendation_id}: {rec.title}",
                        f"* **Target Component:** `{rec.target_component}`",
                        f"* **Action Type:** `{rec.action_type.value}`",
                        f"* **Associated Cluster:** `{rec.cluster_id}`",
                        f"* **Description:** {rec.description}",
                        "",
                        "**Suggested Patch:**",
                        rec.suggested_patch,
                        "",
                    ]
                )

        return "\n".join(md_lines)

    def render_json(self, report: FlywheelReport) -> str:
        """Renders the FlywheelReport into JSON format."""
        return json.dumps(report.model_dump(), indent=2)
