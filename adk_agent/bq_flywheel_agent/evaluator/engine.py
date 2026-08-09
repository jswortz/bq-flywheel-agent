"""Rubric Evaluation Engine coordinating metric calculations and composite trajectory scoring."""

import logging
from typing import Any

from bq_flywheel_agent.config import Settings, settings
from bq_flywheel_agent.evaluator.metrics import (
    evaluate_custom_rubric_llm,
    evaluate_groundedness_llm,
    evaluate_sla_bounds,
    evaluate_tool_accuracy,
)
from bq_flywheel_agent.models import EvaluationResult, TraceTrajectory

logger = logging.getLogger(__name__)


class RubricEvaluator:
    """Orchestrates trajectory evaluation across all core metrics and composite scoring."""

    def __init__(self, cfg: Settings | None = None, genai_client: Any | None = None):
        self.cfg = cfg or settings
        self.genai_client = genai_client

    def evaluate_trajectory(self, trajectory: TraceTrajectory) -> EvaluationResult:
        """Evaluates a single TraceTrajectory against all rubric metrics."""
        m_tool = evaluate_tool_accuracy(trajectory)
        m_sla = evaluate_sla_bounds(trajectory, target_sla_ms=self.cfg.target_sla_ms)
        m_ground = evaluate_groundedness_llm(
            trajectory,
            genai_client=self.genai_client,
            judge_model=self.cfg.eval_judge_model,
        )
        m_custom = evaluate_custom_rubric_llm(
            trajectory,
            genai_client=self.genai_client,
            judge_model=self.cfg.eval_judge_model,
        )

        metrics = [m_tool, m_sla, m_ground, m_custom]

        # Composite score (weighted mean: tool=0.35, groundedness=0.35, sla=0.15, custom=0.15)
        weights = [0.35, 0.15, 0.35, 0.15]
        composite = sum(m.score * w for m, w in zip(metrics, weights, strict=False))
        composite_score = round(max(0.0, min(1.0, composite)), 3)

        is_degraded = composite_score < self.cfg.failure_cluster_threshold or trajectory.is_error

        return EvaluationResult(
            trace_id=trajectory.trace_id,
            session_id=trajectory.session_id,
            composite_score=composite_score,
            metric_scores=metrics,
            is_degraded=is_degraded,
        )

    def evaluate_batch(
        self, trajectories: list[TraceTrajectory], sampling_rate: float | None = None
    ) -> list[EvaluationResult]:
        """Evaluates trajectories with smart sampling (error traces + sampled healthy traces)."""
        rate = sampling_rate if sampling_rate is not None else self.cfg.eval_sampling_rate
        results: list[EvaluationResult] = []

        for idx, traj in enumerate(trajectories):
            # Always evaluate error or degraded-suspect trajectories
            if traj.is_error or any(tc.is_error for step in traj.steps for tc in step.tool_calls):
                eval_res = self.evaluate_trajectory(traj)
                results.append(eval_res)
            else:
                # Apply sampling rate for healthy trajectories
                if rate >= 1.0 or (idx % int(1.0 / max(rate, 0.01))) == 0:
                    eval_res = self.evaluate_trajectory(traj)
                    results.append(eval_res)

        return results
