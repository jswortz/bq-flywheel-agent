"""Flywheel analysis tool for the Gemini Enterprise agent.

Serves the latest real-data GEAP failure-cluster report as a compact, taxonomy-tagged summary
the agent presents as text/markdown in Gemini Enterprise. Both this tool and
``get_remediation_and_jira_prompts`` read the SAME packaged report snapshot, so the report and
the generated Jira tickets always agree on cluster count and headline metrics. The snapshot is
regenerated from the live BigQuery traces by the pipeline:
``uv run bq-flywheel run --export-json --all-time``.
"""

import json
import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_SNAPSHOT = Path(__file__).parent / "flywheel_report_snapshot.json"

# The report is computed over an intentionally-adversarial failure-probe cohort, so ~100%
# degradation is expected by design. Surface this deterministically (do not rely on the model).
_COHORT_CAVEAT = (
    "Injected failure-probe cohort — high/total degradation is expected by design. These are "
    "adversarial probe traces used to exercise the flywheel, not steady-state production traffic."
)


def _snapshot_generated_at() -> str:
    """ISO-ish timestamp of the packaged report snapshot (file mtime), for provenance."""
    try:
        return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(_SNAPSHOT.stat().st_mtime))
    except OSError:
        return "unknown"


def _summarize(report: dict) -> dict:
    """Compact the full FlywheelReport into a UI-friendly summary."""
    return {
        "source": report.get("_source", "unknown"),
        "generated_at": _snapshot_generated_at(),
        "note": _COHORT_CAVEAT,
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
                # Full native detail from the managed GEAP Automatic Loss Analysis API when present
                # (l1/l2 categories, description, per-example failed rubrics + rationales).
                "loss_analysis": c.get("loss_analysis"),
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
    # Respect a source tag baked into the snapshot (e.g. managed Vertex loss analysis); else default.
    data["_source"] = data.get("_source") or (
        "flywheel report over 13 real geap_telemetry.otel_spans_v1 traces"
    )
    return data


def analyze_failure_clusters() -> dict:
    """Return the geap-tour coordinator's GEAP failure clusters from the latest flywheel report.

    Serves the packaged report snapshot computed by the BQ Flywheel pipeline over the
    coordinator's real OpenTelemetry traces in BigQuery: each trajectory is scored against the
    geap_tour rubrics and failures are grouped into GEAP semantic failure clusters (taxonomy
    multi_turn_task_success_v1) with root causes and recommended fixes. This reads the SAME
    source as ``get_remediation_and_jira_prompts`` so the report and the Jira tickets never
    disagree on cluster count or headline metrics. Regenerate with
    ``uv run bq-flywheel run --export-json --all-time``.

    Returns:
        A summary dict with source/generated_at provenance, a cohort caveat note, total/degraded
        trace counts, average composite score, the list of failure_clusters (id, title, category,
        loss_pattern, frequency, root_cause, exemplars), and per-cluster recommendations.
    """
    summary = _summarize(_load_snapshot())
    logger.info("Flywheel report served with %d clusters.", len(summary["failure_clusters"]))
    return summary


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
