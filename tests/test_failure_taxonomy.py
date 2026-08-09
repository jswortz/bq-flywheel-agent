"""Offline test locking in distinct GEAP failure clusters per failure mode.

Constructs three synthetic trajectories (schema violation, hallucinated arguments,
retry loop / timeout) and asserts the analyzer yields three distinct clusters with the
correct GEAP taxonomy categories and loss patterns — the core fix for the previous
single-cluster collapse. Fully offline (no BigQuery, no LLM judge).
"""

from bq_flywheel_agent.clustering.failure_analyzer import GEAPFailureClusterAnalyzer
from bq_flywheel_agent.evaluator.engine import RubricEvaluator
from bq_flywheel_agent.models import AgentStepSpan, ToolCallSpan, TraceTrajectory


def _traj(
    trace_id: str, tool_calls: list[ToolCallSpan], latency_ms: float = 60000.0
) -> TraceTrajectory:
    return TraceTrajectory(
        trace_id=trace_id,
        session_id=f"sess-{trace_id}",
        user_query="do the thing",
        final_output="Failed to complete request.",
        steps=[AgentStepSpan(step_number=1, tool_calls=tool_calls)],
        total_latency_ms=latency_ms,
        is_error=True,
        status_code="ERROR",
    )


def _tool(name: str, err: str) -> ToolCallSpan:
    return ToolCallSpan(tool_name=name, is_error=True, error_message=err)


def test_three_distinct_failure_clusters():
    schema = _traj(
        "tr-schema",
        [_tool("execute_bq_query", "SyntaxError: Unquoted column name 'total-user-count'")],
    )
    hallucinate = _traj(
        "tr-hallucinate",
        [_tool("search_logs", "InvalidArgument: 'deep_regex_scan' is not a valid parameter.")],
    )
    loop = _traj(
        "tr-loop",
        [
            _tool("get_dataproc_job_status", "504 Gateway Timeout: Cluster unavailable"),
            _tool("get_dataproc_job_status", "504 Gateway Timeout: Cluster unavailable"),
        ],
        latency_ms=900000.0,
    )

    trajectories = [schema, hallucinate, loop]
    eval_results = RubricEvaluator().evaluate_batch(trajectories)
    clusters = GEAPFailureClusterAnalyzer().analyze_failures(eval_results, trajectories)

    # Three degraded traces → three distinct clusters (not one collapsed bucket).
    assert len(clusters) == 3

    by_category = {c.category.value for c in clusters}
    assert by_category == {"Tool Calling", "Hallucination", "Tool Quality"}

    # Each cluster keeps its own frequency of 1 and a GEAP loss pattern.
    assert all(c.frequency == 1 for c in clusters)
    assert all(c.loss_pattern for c in clusters)

    titles = {c.category.value: c.title for c in clusters}
    assert titles["Tool Calling"] == "Tool Parameter Schema Violation"
    assert titles["Hallucination"] == "Hallucinated Tool Arguments"
    assert titles["Tool Quality"] == "Infinite Reasoning Loop & Tool Retry"
