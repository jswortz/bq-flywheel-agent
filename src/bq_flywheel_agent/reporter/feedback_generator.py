"""Flywheel Reporter for generating optimization recommendations and markdown feedback reports."""

import json
from datetime import datetime

from bq_flywheel_agent.config import Settings, settings
from bq_flywheel_agent.models import (
    ActionType,
    EvaluationResult,
    FailureCategory,
    FailureCluster,
    FlywheelReport,
    OptimizationRecommendation,
)


class FlywheelReporter:
    """Produces structured optimization recommendations and Markdown evaluation reports."""

    def __init__(self, cfg: Settings | None = None):
        self.cfg = cfg or settings

    def generate_recommendations(
        self, clusters: list[FailureCluster]
    ) -> list[OptimizationRecommendation]:
        """Generates optimization recommendations for failure clusters."""
        recs: list[OptimizationRecommendation] = []

        for idx, cluster in enumerate(clusters, start=1):
            rec_id = f"REC-{idx:02d}"

            if cluster.category == FailureCategory.TOOL_INTEGRATION:
                recs.append(
                    OptimizationRecommendation(
                        recommendation_id=rec_id,
                        target_component="geap-tour-coordinator",
                        cluster_id=cluster.cluster_id,
                        title=f"Fix Tool Schema Signature for {cluster.title}",
                        action_type=ActionType.TOOL_SCHEMA_PATCH,
                        description=(
                            f"Identified {cluster.frequency} tool integration failure(s). "
                            f"Root cause: {cluster.root_cause}"
                        ),
                        suggested_patch=(
                            "```python\n"
                            "# Update ADK tool docstring for column identifier quoting\n"
                            "@tool\n"
                            "def execute_bq_query(query: str) -> str:\n"
                            '    """Executes BigQuery SQL. Quote special column names."""\n'
                            "```"
                        ),
                    )
                )

            elif cluster.category == FailureCategory.CONTROL_FLOW:
                recs.append(
                    OptimizationRecommendation(
                        recommendation_id=rec_id,
                        target_component="geap-tour-coordinator",
                        cluster_id=cluster.cluster_id,
                        title=f"Refine System Instruction for Control Flow ({cluster.title})",
                        action_type=ActionType.PROMPT_REFINEMENT,
                        description=(
                            f"Detected {cluster.frequency} control flow retry failure(s). "
                            f"Root cause: {cluster.root_cause}"
                        ),
                        suggested_patch=(
                            "```markdown\n"
                            "### System Instruction Addition\n"
                            "- On 404 / missing resource, DO NOT retry identical parameters.\n"
                            "- Inform user or request valid parameters if missing.\n"
                            "```"
                        ),
                    )
                )

            else:  # CONTEXT_MODEL
                recs.append(
                    OptimizationRecommendation(
                        recommendation_id=rec_id,
                        target_component="geap-tour-coordinator",
                        cluster_id=cluster.cluster_id,
                        title=f"Add Fallback Rule for Grounding ({cluster.title})",
                        action_type=ActionType.FALLBACK_RULE,
                        description=(
                            f"Identified {cluster.frequency} grounding / incomplete trace(s). "
                            f"Root cause: {cluster.root_cause}"
                        ),
                        suggested_patch=(
                            "```markdown\n"
                            "### Grounding Rule\n"
                            "Verify that response directly addresses user prompt constraints.\n"
                            "If required data is missing from tool outputs, state assumptions.\n"
                            "```"
                        ),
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
            "---",
            "",
            "## 2. GEAP Failure Clusters",
            "",
        ]

        if not report.failure_clusters:
            md_lines.append("No degraded execution trajectories were detected in this cohort.")
        else:
            for cluster in report.failure_clusters:
                exemplars = ", ".join(f"`{tid}`" for tid in cluster.exemplar_trace_ids)
                md_lines.extend(
                    [
                        f"### {cluster.cluster_id}: {cluster.title}",
                        f"* **Category:** `{cluster.category.value}`",
                        f"* **Frequency:** {cluster.frequency} occurrence(s)",
                        f"* **Failure Mode:** `{cluster.failure_mode}`",
                        f"* **Root Cause:** {cluster.root_cause}",
                        f"* **Exemplar Trace IDs:** {exemplars}",
                        "",
                    ]
                )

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
