"""Data models for OpenTelemetry traces, evaluation metrics, failure clusters,
and optimization recommendations.
"""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class RawSpanAttribute(BaseModel):
    """Attribute key-value pair in an OTel span."""

    key: str
    value: str


class RawSpanEvent(BaseModel):
    """Event occurring during an OTel span execution."""

    name: str
    timestamp: str | None = None
    attributes: list[RawSpanAttribute] = Field(default_factory=list)


class RawSpanStatus(BaseModel):
    """Status info of an OTel span."""

    code: str = "OK"  # OK, ERROR, UNSET
    description: str | None = None


class RawOTelSpan(BaseModel):
    """Raw span record from BigQuery otel_spans_v1 table."""

    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    name: str
    kind: str = "INTERNAL"
    start_time: str
    end_time: str
    attributes: list[RawSpanAttribute] = Field(default_factory=list)
    events: list[RawSpanEvent] = Field(default_factory=list)
    status: RawSpanStatus = Field(default_factory=RawSpanStatus)

    def get_attribute(self, key: str, default: str | None = None) -> str | None:
        """Helper to extract an attribute value by key."""
        for attr in self.attributes:
            if attr.key == key:
                return attr.value
        return default


class ToolCallSpan(BaseModel):
    """Data model for a single tool call within an agent step."""

    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    output: str | None = None
    is_error: bool = False
    error_message: str | None = None
    latency_ms: float = 0.0


class AgentStepSpan(BaseModel):
    """Data model for an intermediate agent reasoning & tool execution step."""

    step_number: int
    system_instruction: str = ""
    prompt: str = ""
    model_response: str = ""
    tool_calls: list[ToolCallSpan] = Field(default_factory=list)


class TraceTrajectory(BaseModel):
    """Reconstructed execution trajectory for a full agent session/trace."""

    trace_id: str
    session_id: str = ""
    agent_name: str = "geap-tour-coordinator"
    start_time: str = ""
    end_time: str = ""
    user_query: str = ""
    final_output: str = ""
    steps: list[AgentStepSpan] = Field(default_factory=list)
    total_latency_ms: float = 0.0
    total_tokens: int = 0
    is_error: bool = False
    status_code: str = "OK"
    status_description: str | None = None


class MetricScore(BaseModel):
    """Evaluation output for a single metric rubric."""

    metric_name: str
    score: float = Field(ge=0.0, le=1.0)
    reasoning: str
    failure_mode: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvaluationResult(BaseModel):
    """Aggregated evaluation results for a single trajectory."""

    trace_id: str
    session_id: str
    composite_score: float = Field(ge=0.0, le=1.0)
    metric_scores: list[MetricScore] = Field(default_factory=list)
    is_degraded: bool = False


class FailureCategory(StrEnum):
    """GEAP Automatic Loss Analysis taxonomy (``multi_turn_task_success_v1``).

    Categories mirror the official GEAP Evaluation & Failure Cluster specification
    (docs.cloud.google.com/gemini-enterprise-agent-platform/optimize/evaluation/view-results).
    """

    HALLUCINATION = "Hallucination"
    INSTRUCTION_FOLLOWING = "Instruction Following"
    TOOL_CALLING = "Tool Calling"
    TOOL_OUTPUT_HANDLING = "Tool Output Handling"
    TOOL_QUALITY = "Tool Quality"


class FailureCluster(BaseModel):
    """GEAP Failure Cluster grouping degraded trajectories.

    ``category`` + ``loss_pattern`` follow the GEAP Automatic Loss Analysis model:
    each failure is classified into a predefined loss pattern under a taxonomy category,
    then grouped into a semantic cluster.
    """

    cluster_id: str
    category: FailureCategory
    title: str
    root_cause: str
    frequency: int = 0
    exemplar_trace_ids: list[str] = Field(default_factory=list)
    failure_mode: str = ""
    loss_pattern: str = ""
    taxonomy: str = "multi_turn_task_success_v1"
    # Full native detail from the managed GEAP Automatic Loss Analysis API
    # (client.evals.generate_loss_clusters): source cluster id, l1/l2 categories, description, and
    # per-example failed rubrics + rationales. None when produced by the deterministic clusterer.
    loss_analysis: dict[str, Any] | None = None


class ActionType(StrEnum):
    """Type of optimization recommendation."""

    PROMPT_REFINEMENT = "PROMPT_REFINEMENT"
    TOOL_SCHEMA_PATCH = "TOOL_SCHEMA_PATCH"
    FALLBACK_RULE = "FALLBACK_RULE"


class OptimizationRecommendation(BaseModel):
    """Actionable recommendation for coordinator agent improvement."""

    recommendation_id: str
    target_component: str = "geap-tour-coordinator"
    cluster_id: str
    title: str
    action_type: ActionType
    description: str
    suggested_patch: str


class FlywheelReport(BaseModel):
    """Complete BQ Flywheel evaluation and feedback report."""

    report_id: str
    timestamp: str
    geap_instance_id: str
    total_traces_analyzed: int
    degraded_traces_count: int
    average_composite_score: float
    evaluation_results: list[EvaluationResult] = Field(default_factory=list)
    failure_clusters: list[FailureCluster] = Field(default_factory=list)
    recommendations: list[OptimizationRecommendation] = Field(default_factory=list)
