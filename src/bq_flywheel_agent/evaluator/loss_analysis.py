"""Managed GEAP Automatic Loss Analysis via the Vertex GenAI SDK.

Opt-in alternative to the deterministic clusterer (``clustering/failure_analyzer.py``): converts
our reconstructed OTel ``TraceTrajectory`` objects into the Vertex multi-turn ``AgentData`` shape,
runs the managed ``multi_turn_task_success_v1`` autorater, then calls
``client.evals.generate_loss_clusters`` (``google-cloud-aiplatform``) and adapts the returned
``LossCluster`` objects back into our ``FailureCluster`` model, so the reporter/agent are unchanged.

Constraints (why this is opt-in, not the default):
- The API is **experimental** and available only in the **``global``** region.
- It needs ``google-cloud-aiplatform`` (not a base pipeline dependency) — imported lazily.
- It is **billable + non-deterministic** (a live autorater pass + a service-generated taxonomy),
  so the deterministic clusterer stays the default. Enable with ``--use-vertex-loss-analysis``.

Contract (verified against google-cloud-aiplatform 1.156):
``vertexai.Client(location="global").evals`` →
``evaluate(dataset=EvaluationDataset(eval_cases=[EvalCase(agent_data=AgentData(turns=[...]))]),
metrics=[RubricMetric.MULTI_TURN_TASK_SUCCESS])`` → ``EvaluationResult`` →
``generate_loss_clusters(eval_result=..., metric=..., config=LossAnalysisConfig(...))`` (an LRO).
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bq_flywheel_agent.clustering.taxonomy import (
    LOSS_GROUNDING,
    LOSS_HALLUCINATION_OF_ACTION,
    LOSS_SLA_EFFICIENCY,
    LOSS_TOOL_FAILURE,
    TAXONOMY_ID,
    TITLE_GROUNDING,
    TITLE_HALLUCINATED_ARGS,
    TITLE_RETRY_LOOP,
    TITLE_SCHEMA_VIOLATION,
    TITLE_SLA_BREACH,
)
from bq_flywheel_agent.models import (
    EvaluationResult,
    FailureCategory,
    FailureCluster,
    TraceTrajectory,
)

if TYPE_CHECKING:
    from bq_flywheel_agent.config import Settings

logger = logging.getLogger(__name__)

# The API is documented + enforced as global-region only.
LOSS_ANALYSIS_LOCATION = "global"

# On-disk cache for loss-analysis results (the autorater + LRO can take minutes and is billable).
DEFAULT_CACHE_DIR = Path(".flywheel_cache")

# Map the service-generated L1 taxonomy category (free string) onto our GEAP FailureCategory enum.
_L1_TO_CATEGORY = {
    "hallucination": FailureCategory.HALLUCINATION,
    "instruction following": FailureCategory.INSTRUCTION_FOLLOWING,
    "instruction_following": FailureCategory.INSTRUCTION_FOLLOWING,
    "tool calling": FailureCategory.TOOL_CALLING,
    "tool_calling": FailureCategory.TOOL_CALLING,
    "tool use": FailureCategory.TOOL_CALLING,
    "tool output handling": FailureCategory.TOOL_OUTPUT_HANDLING,
    "tool_output_handling": FailureCategory.TOOL_OUTPUT_HANDLING,
    "tool response": FailureCategory.TOOL_OUTPUT_HANDLING,
    "tool quality": FailureCategory.TOOL_QUALITY,
    "tool_quality": FailureCategory.TOOL_QUALITY,
}


def build_loss_analysis_client(cfg: Settings) -> Any | None:
    """Construct a global-region ``vertexai.Client`` for loss analysis, or ``None`` on failure.

    Lazily imports ``google-cloud-aiplatform`` so the base pipeline (and its tests) never require
    it. Returns ``None`` if the dependency is missing or the client cannot be built, letting the
    caller fall back to the deterministic clusterer.
    """
    try:
        from vertexai import Client

        client = Client(project=cfg.gcp_project_id, location=LOSS_ANALYSIS_LOCATION)
        if not getattr(client._api_client, "vertexai", False):
            logger.warning("Loss-analysis client is not in Vertex/GEAP mode; disabling.")
            return None
        return client
    except ImportError:
        logger.warning(
            "google-cloud-aiplatform not installed; install the 'vertex' extra to enable "
            "--use-vertex-loss-analysis. Falling back to the deterministic clusterer."
        )
        return None
    except Exception as e:  # pragma: no cover - env/credential dependent
        logger.warning("Could not build loss-analysis client (%s); falling back.", e)
        return None


def _adapt_category(l1: str) -> FailureCategory:
    key = (l1 or "").strip().lower()
    if key in _L1_TO_CATEGORY:
        return _L1_TO_CATEGORY[key]
    # Keyword fallback for unforeseen service strings.
    if "hallucinat" in key:
        return FailureCategory.HALLUCINATION
    if "instruction" in key:
        return FailureCategory.INSTRUCTION_FOLLOWING
    if "output" in key or "response" in key or "ground" in key:
        return FailureCategory.TOOL_OUTPUT_HANDLING
    if "quality" in key or "loop" in key or "retry" in key or "timeout" in key:
        return FailureCategory.TOOL_QUALITY
    return FailureCategory.TOOL_CALLING


def _adapt_title(category: FailureCategory, l2: str) -> tuple[str, str]:
    """Map the L2 loss pattern onto our stable TITLE_* + LOSS_* constants.

    Titles are the keys the reporter uses to select remediation patches, so an unmapped L2 must
    still resolve to a sensible existing title (never a novel string) to avoid a generic fallback.
    """
    l2l = (l2 or "").strip().lower()
    if any(k in l2l for k in ("retry", "loop", "timeout", "504", "503")):
        return TITLE_RETRY_LOOP, LOSS_TOOL_FAILURE
    if any(k in l2l for k in ("schema", "parameter", "syntax", "argument type", "malformed")):
        return TITLE_SCHEMA_VIOLATION, LOSS_TOOL_FAILURE
    if "hallucin" in l2l:
        return TITLE_HALLUCINATED_ARGS, LOSS_HALLUCINATION_OF_ACTION
    if any(k in l2l for k in ("ground", "goal", "completion", "faithful")):
        return TITLE_GROUNDING, LOSS_GROUNDING
    if any(k in l2l for k in ("sla", "latency", "efficien", "slow")):
        return TITLE_SLA_BREACH, LOSS_SLA_EFFICIENCY
    # Category-driven default so remediation keys always resolve.
    by_cat = {
        FailureCategory.HALLUCINATION: (TITLE_HALLUCINATED_ARGS, LOSS_HALLUCINATION_OF_ACTION),
        FailureCategory.INSTRUCTION_FOLLOWING: (TITLE_SLA_BREACH, LOSS_SLA_EFFICIENCY),
        FailureCategory.TOOL_CALLING: (TITLE_SCHEMA_VIOLATION, LOSS_TOOL_FAILURE),
        FailureCategory.TOOL_OUTPUT_HANDLING: (TITLE_GROUNDING, LOSS_GROUNDING),
        FailureCategory.TOOL_QUALITY: (TITLE_RETRY_LOOP, LOSS_TOOL_FAILURE),
    }
    return by_cat[category]


def _trajectory_to_eval_case(traj: TraceTrajectory, vt: Any, gt: Any) -> Any:
    """Convert a reconstructed trajectory into a Vertex multi-turn ``EvalCase`` with ``AgentData``.

    One conversation turn (User Input -> Agent Response cycle): a user event, then per-step model
    text + tool function_call/function_response events (errors surfaced in the response), then the
    final model output.
    """
    agent_id = traj.agent_name or "geap-tour-coordinator"
    instruction = next((s.system_instruction for s in traj.steps if s.system_instruction), "")

    events: list[Any] = [
        vt.evals.AgentEvent(
            author="user",
            content=gt.Content(role="user", parts=[gt.Part(text=traj.user_query or "(no query)")]),
        )
    ]
    for step in traj.steps:
        if step.model_response:
            events.append(
                vt.evals.AgentEvent(
                    author=agent_id,
                    content=gt.Content(role="model", parts=[gt.Part(text=step.model_response)]),
                )
            )
        for call in step.tool_calls:
            events.append(
                vt.evals.AgentEvent(
                    author=agent_id,
                    content=gt.Content(
                        role="model",
                        parts=[
                            gt.Part(
                                function_call=gt.FunctionCall(
                                    name=call.tool_name, args=call.arguments or {}
                                )
                            )
                        ],
                    ),
                )
            )
            response = (
                {"error": call.error_message or "tool error"}
                if call.is_error
                else {"output": call.output or ""}
            )
            events.append(
                vt.evals.AgentEvent(
                    author="user",
                    content=gt.Content(
                        role="user",
                        parts=[
                            gt.Part(
                                function_response=gt.FunctionResponse(
                                    name=call.tool_name, response=response
                                )
                            )
                        ],
                    ),
                )
            )
    if traj.final_output:
        events.append(
            vt.evals.AgentEvent(
                author=agent_id,
                content=gt.Content(role="model", parts=[gt.Part(text=traj.final_output)]),
            )
        )

    agent_config = vt.evals.AgentConfig(
        agent_id=agent_id,
        agent_type="LlmAgent",
        description="GEAP tour coordinator: travel/expense agent with tool calling.",
        instruction=instruction or None,
    )
    agent_data = vt.evals.AgentData(
        agents={agent_id: agent_config},
        turns=[vt.evals.ConversationTurn(turn_index=0, turn_id="turn_0", events=events)],
    )
    return vt.EvalCase(
        eval_case_id=traj.trace_id,
        prompt=gt.Content(role="user", parts=[gt.Part(text=traj.user_query or "(no query)")]),
        agent_data=agent_data,
    )


def _cohort_signature(degraded: list[TraceTrajectory], max_clusters: int | None) -> str:
    """Stable hash of the degraded cohort's content — the cache key. Changes iff the traces
    (ids, queries, final outputs, tool errors) or the requested cluster count change."""
    payload = {
        "metric": TAXONOMY_ID,
        "max_clusters": max_clusters or 0,
        "traces": sorted(
            "|".join(
                [t.trace_id, t.user_query or "", t.final_output or ""]
                + [
                    f"{c.tool_name}:{int(c.is_error)}:{c.error_message or ''}"
                    for s in t.steps
                    for c in s.tool_calls
                ]
            )
            for t in degraded
        ),
    }
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


def _load_cached(path: Path) -> list[FailureCluster] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [FailureCluster.model_validate(d) for d in data]
    except Exception as e:  # pragma: no cover - corrupt/missing cache
        logger.warning("Ignoring unreadable loss-cluster cache %s (%s).", path, e)
        return None


def _echoed_trace_id(echoed: Any, known_ids: set[str]) -> str:
    """Find the known degraded trace id embedded in an example's echoed evaluation_result dict."""
    if not echoed:
        return ""
    hay = json.dumps(echoed, default=str)
    return next((tid for tid in known_ids if tid in hay), "")


def _exemplar_ids(examples: list[Any], known_ids: set[str]) -> list[str]:
    """Recover exemplar trace ids. Inline (non-persisted) results have no evaluation_item resource
    name, so also scan the echoed evaluation_result dict for any known degraded trace id."""
    ids: list[str] = []
    for ex in examples:
        rid = (getattr(ex, "evaluation_item", "") or "").split("/")[-1]
        if not rid:
            rid = _echoed_trace_id(getattr(ex, "evaluation_result", None), known_ids)
        if rid and rid not in ids:
            ids.append(rid)
    return ids


def _loss_analysis_detail(lc: Any, entry: Any, known_ids: set[str]) -> dict[str, Any]:
    """Serialize the FULL native LossCluster detail for export to Gemini Enterprise: source cluster
    id, l1/l2/description, item_count, and per-example failed rubrics + rationales."""
    examples: list[dict[str, Any]] = []
    for ex in getattr(lc, "examples", []) or []:
        echoed = getattr(ex, "evaluation_result", None) or {}
        rubric_desc = (echoed.get("rubric_descriptions") if isinstance(echoed, dict) else {}) or {}
        failed = [
            {
                "rubric_id": getattr(fr, "rubric_id", ""),
                "classification_rationale": getattr(fr, "classification_rationale", ""),
                "rubric": rubric_desc.get(getattr(fr, "rubric_id", ""), ""),
            }
            for fr in getattr(ex, "failed_rubrics", []) or []
        ]
        examples.append(
            {
                "trace_id": _echoed_trace_id(echoed, known_ids),
                "failed_rubrics": failed,
            }
        )
    return {
        "source_cluster_id": getattr(lc, "cluster_id", ""),
        "l1_category": getattr(entry, "l1_category", "") if entry else "",
        "l2_category": getattr(entry, "l2_category", "") if entry else "",
        "description": getattr(entry, "description", "") if entry else "",
        "item_count": getattr(lc, "item_count", 0),
        "examples": examples,
    }


def generate_failure_clusters(
    client: Any,
    eval_results: list[EvaluationResult],
    trajectories: list[TraceTrajectory],
    cfg: Settings,
    max_clusters: int | None = None,
    use_cache: bool = True,
    cache_dir: Path | None = None,
) -> list[FailureCluster]:
    """Run managed Vertex loss analysis over the degraded cohort → ``FailureCluster`` list.

    Mirrors ``GEAPFailureClusterAnalyzer.analyze_failures``: selects degraded trajectories, runs the
    ``multi_turn_task_success_v1`` autorater to mint an ``EvaluationResult``, calls the
    ``generate_loss_clusters`` LRO, and adapts the returned taxonomy onto our ``FailureCluster``
    model. Results are cached on disk keyed by the cohort content (the autorater + LRO are slow and
    billable); pass ``use_cache=False`` to force a refresh. Returns ``[]`` on any failure so the
    caller can fall back to the deterministic path.
    """
    from google.genai import types as gt
    from vertexai._genai import types as vt

    degraded_ids = {r.trace_id for r in eval_results if r.is_degraded}
    degraded = [t for t in trajectories if t.trace_id in degraded_ids]
    if not degraded:
        logger.info("No degraded trajectories; skipping Vertex loss analysis.")
        return []

    cache_dir = cache_dir or DEFAULT_CACHE_DIR
    cache_path = cache_dir / f"loss_clusters_{_cohort_signature(degraded, max_clusters)}.json"
    if use_cache and cache_path.exists():
        cached = _load_cached(cache_path)
        if cached is not None:
            logger.info("Loaded %d loss clusters from cache %s.", len(cached), cache_path)
            return cached

    try:
        dataset = vt.EvaluationDataset(
            eval_cases=[_trajectory_to_eval_case(t, vt, gt) for t in degraded],
            candidate_name=degraded[0].agent_name or "geap-tour-coordinator",
        )
        logger.info(
            "Running Vertex multi_turn_task_success_v1 autorater over %d degraded traces "
            "(global region, billable)...",
            len(degraded),
        )
        eval_result = client.evals.evaluate(
            dataset=dataset, metrics=[vt.RubricMetric.MULTI_TURN_TASK_SUCCESS]
        )
        logger.info("Autorater complete; calling generate_loss_clusters (LRO)...")
        response = client.evals.generate_loss_clusters(
            eval_result=eval_result,
            metric=vt.RubricMetric.MULTI_TURN_TASK_SUCCESS,
            config=vt.LossAnalysisConfig(max_top_cluster_count=max_clusters or 0),
        )
    except Exception as e:  # pragma: no cover - live-service dependent
        logger.warning("Vertex loss analysis failed (%s); falling back to deterministic path.", e)
        return []

    results = getattr(response, "results", None) or []
    if not results:
        logger.warning("generate_loss_clusters returned no results; falling back.")
        return []

    clusters: list[FailureCluster] = []
    for i, lc in enumerate(getattr(results[0], "clusters", []) or [], start=1):
        entry = getattr(lc, "taxonomy_entry", None)
        l1 = getattr(entry, "l1_category", "") if entry else ""
        l2 = getattr(entry, "l2_category", "") if entry else ""
        description = getattr(entry, "description", "") if entry else ""
        category = _adapt_category(l1)
        title, loss_pattern = _adapt_title(category, l2)

        examples = getattr(lc, "examples", []) or []
        exemplar_ids = _exemplar_ids(examples, degraded_ids)
        rationale = ""
        for ex in examples:
            for fr in getattr(ex, "failed_rubrics", []) or []:
                if getattr(fr, "classification_rationale", ""):
                    rationale = fr.classification_rationale
                    break
            if rationale:
                break

        clusters.append(
            FailureCluster(
                cluster_id=f"FC-{i:02d}",
                category=category,
                title=title,
                root_cause=(description or rationale or f"{l1}: {l2}").strip(),
                frequency=getattr(lc, "item_count", len(exemplar_ids)) or len(exemplar_ids),
                exemplar_trace_ids=exemplar_ids,
                failure_mode=l2 or title,  # the API's native L2 loss pattern, verbatim
                loss_pattern=loss_pattern,
                taxonomy=TAXONOMY_ID,
                loss_analysis=_loss_analysis_detail(lc, entry, degraded_ids),
            )
        )

    # Backfill exemplar trace ids: inline loss analysis does not persist EvaluationItems, so borrow
    # the deterministic classifier's per-title trace grouping, keeping Jira evidence + drilldowns
    # populated. (The API supplies the semantic clusters + root causes; this only fills exemplars.)
    if any(not c.exemplar_trace_ids for c in clusters):
        from bq_flywheel_agent.clustering import (
            GEAPFailureClusterAnalyzer,
        )

        det = GEAPFailureClusterAnalyzer().analyze_failures(eval_results, trajectories)
        by_title = {d.title: d.exemplar_trace_ids for d in det}
        for c in clusters:
            if not c.exemplar_trace_ids and by_title.get(c.title):
                c.exemplar_trace_ids = by_title[c.title]
                c.frequency = c.frequency or len(c.exemplar_trace_ids)

    logger.info("Vertex loss analysis produced %d failure clusters.", len(clusters))
    if clusters:
        try:
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(
                json.dumps([c.model_dump(mode="json") for c in clusters], indent=2),
                encoding="utf-8",
            )
            logger.info("Cached loss clusters to %s.", cache_path)
        except OSError as e:  # pragma: no cover
            logger.warning("Could not write loss-cluster cache (%s).", e)
    return clusters
