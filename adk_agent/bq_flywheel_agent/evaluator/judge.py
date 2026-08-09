"""Factory for the Gemini LLM-as-a-Judge client (Vertex AI).

The client is dependency-injected into ``RubricEvaluator`` only for real runs; unit tests
construct the evaluator without a client and exercise the deterministic heuristic path.
"""

import logging
from typing import Any

from bq_flywheel_agent.config import Settings, settings

logger = logging.getLogger(__name__)


def build_genai_client(cfg: Settings | None = None) -> Any | None:
    """Build a google-genai client backed by Vertex AI for LLM-as-a-Judge scoring.

    Returns ``None`` (with a warning) if the client cannot be constructed, so the
    evaluator gracefully falls back to deterministic heuristic scoring rather than failing.
    """
    cfg = cfg or settings
    try:
        from google import genai

        client = genai.Client(
            vertexai=True,
            project=cfg.gcp_project_id,
            location=cfg.gcp_region,
        )
        logger.info(
            "Initialized Vertex GenAI judge client (project=%s, location=%s, model=%s).",
            cfg.gcp_project_id,
            cfg.gcp_region,
            cfg.eval_judge_model,
        )
        return client
    except Exception as e:  # pragma: no cover - depends on runtime credentials
        logger.warning(f"Could not build Vertex GenAI judge client: {e}. Using heuristic fallback.")
        return None
