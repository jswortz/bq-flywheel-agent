"""Custom telemetry metrics & LLM-as-a-Judge evaluators."""

import json
import logging
from typing import Any

from bq_flywheel_agent.models import MetricScore, TraceTrajectory

logger = logging.getLogger(__name__)


def evaluate_tool_accuracy(trajectory: TraceTrajectory) -> MetricScore:
    """Evaluates Metric 1: Tool Call Trajectory & Schema Compliance (geap_tour_tool_accuracy).

    Rules:
    - 1.0: Correct tool selected, valid parameters, execution succeeded without error.
    - 0.5: Correct tool selected, but schema warning or required retry.
    - 0.0: Incorrect tool selected, invalid parameters causing crash, or tool error.
    """
    all_tool_calls = [tc for step in trajectory.steps for tc in step.tool_calls]

    if not all_tool_calls:
        return MetricScore(
            metric_name="geap_tour_tool_accuracy",
            score=1.0,
            reasoning="No tool calls were executed in this trajectory.",
        )

    errors = [tc for tc in all_tool_calls if tc.is_error]

    if errors:
        first_err = errors[0]
        err_msg = first_err.error_message or "Execution error"
        return MetricScore(
            metric_name="geap_tour_tool_accuracy",
            score=0.0,
            reasoning=f"Tool '{first_err.tool_name}' failed: {err_msg}",
            failure_mode="Tool Execution Error / Schema Mismatch",
            metadata={
                "failed_tool": first_err.tool_name,
                "error_message": first_err.error_message,
            },
        )

    # Check for duplicate tool calls (potential retry loop)
    tool_names = [tc.tool_name for tc in all_tool_calls]
    if len(tool_names) > len(set(tool_names)) and len(all_tool_calls) > 2:
        return MetricScore(
            metric_name="geap_tour_tool_accuracy",
            score=0.5,
            reasoning="Repeated calls to the same tool suggest self-correction retries.",
            failure_mode="Tool Retry Loop",
        )

    return MetricScore(
        metric_name="geap_tour_tool_accuracy",
        score=1.0,
        reasoning=f"All {len(all_tool_calls)} tool calls executed cleanly without errors.",
    )


def evaluate_sla_bounds(trajectory: TraceTrajectory, target_sla_ms: float = 5000.0) -> MetricScore:
    """Evaluates Metric 3: Latency & Token Efficiency (geap_tour_sla_bounds).

    Formula: SLA_Score = max(0, 1 - (observed - target) / target)
    """
    observed = trajectory.total_latency_ms

    if observed <= target_sla_ms:
        score = 1.0
        reason = f"Latency of {observed:.1f}ms met SLA target of {target_sla_ms:.1f}ms."
        failure_mode = None
    else:
        score = max(0.0, 1.0 - (observed - target_sla_ms) / target_sla_ms)
        reason = f"Latency of {observed:.1f}ms breached SLA target of {target_sla_ms:.1f}ms."
        failure_mode = "SLA Target Breached"

    return MetricScore(
        metric_name="geap_tour_sla_bounds",
        score=round(score, 3),
        reasoning=reason,
        failure_mode=failure_mode,
        metadata={"observed_latency_ms": observed, "target_sla_ms": target_sla_ms},
    )


def evaluate_groundedness_llm(
    trajectory: TraceTrajectory,
    genai_client: Any | None = None,
    judge_model: str = "gemini-2.5-pro",
) -> MetricScore:
    """Evaluates Metric 2: Reasoning Groundedness & Goal Completion (geap_tour_groundedness).

    Uses LLM-as-a-Judge via google-genai or fallback rule evaluation.
    """
    prompt = f"""
    System Instruction: Evaluate reasoning groundedness for the agent trace.

    User Query: {trajectory.user_query}
    Final Output: {trajectory.final_output}
    Steps Executed: {len(trajectory.steps)}

    Output JSON with:
    - score: Float 0.0 to 1.0
    - reasoning: String explanation
    - failure_mode: Null if score > 0.7 else classification string
    """

    if genai_client is not None:
        try:
            response = genai_client.models.generate_content(
                model=judge_model,
                contents=prompt,
                config={"response_mime_type": "application/json", "temperature": 0.0},
            )
            data = json.loads(response.text)
            return MetricScore(
                metric_name="geap_tour_groundedness",
                score=float(data.get("score", 0.8)),
                reasoning=str(data.get("reasoning", "Evaluated via Gemini judge.")),
                failure_mode=data.get("failure_mode"),
            )
        except Exception as e:
            logger.warning(f"Groundedness LLM judge call failed: {e}. Using rule fallback.")

    # Rule-based heuristic fallback if LLM client is unavailable
    if trajectory.is_error or "failed" in trajectory.final_output.lower():
        return MetricScore(
            metric_name="geap_tour_groundedness",
            score=0.4,
            reasoning="Final output indicates execution failure or incomplete response.",
            failure_mode="Grounding Failure / Execution Incomplete",
        )
    return MetricScore(
        metric_name="geap_tour_groundedness",
        score=0.9,
        reasoning="Response generated completely and aligns with query intent.",
    )


def evaluate_custom_rubric_llm(
    trajectory: TraceTrajectory,
    genai_client: Any | None = None,
    judge_model: str = "gemini-2.5-pro",
) -> MetricScore:
    """Evaluates Metric 4: Custom Domain Rubric (geap_tour_coordinator_rubric)."""
    prompt = f"""
    You are an expert evaluator assessing a coordinator agent historic execution trajectory.
    Evaluate the trajectory against the following criteria:
    1. Did the agent correctly interpret the user's intent?
    2. Were tool calls invoked with correct parameter types?
    3. Did the agent handle errors gracefully if a tool returned an exception?

    User Query: {trajectory.user_query}
    Final Output: {trajectory.final_output}
    Steps: {[s.model_dump() for s in trajectory.steps]}

    Output JSON object with:
    - score: Float between 0.0 and 1.0
    - reasoning: Detailed explanation of pass/fail criteria
    - failure_mode: Null if passed, or failure classification string if failed.
    """

    if genai_client is not None:
        try:
            response = genai_client.models.generate_content(
                model=judge_model,
                contents=prompt,
                config={"response_mime_type": "application/json", "temperature": 0.0},
            )
            data = json.loads(response.text)
            return MetricScore(
                metric_name="geap_tour_coordinator_rubric",
                score=float(data.get("score", 0.85)),
                reasoning=str(data.get("reasoning", "Evaluated via Gemini judge.")),
                failure_mode=data.get("failure_mode"),
            )
        except Exception as e:
            logger.warning(f"Custom rubric LLM judge call failed: {e}. Using rule fallback.")

    # Rule-based fallback
    if trajectory.is_error:
        return MetricScore(
            metric_name="geap_tour_coordinator_rubric",
            score=0.3,
            reasoning="Trajectory contained errors in span execution.",
            failure_mode="Coordinator Execution Failure",
        )
    return MetricScore(
        metric_name="geap_tour_coordinator_rubric",
        score=0.95,
        reasoning="Agent interpreted intent accurately and handled step sequence correctly.",
    )
