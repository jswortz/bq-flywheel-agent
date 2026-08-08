# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License").
"""Offline unit tests for the managed Vertex loss-analysis adapter + cache.

These cover the pure logic (taxonomy adaptation, cohort cache key, cache round-trip) without the
``google-cloud-aiplatform`` dependency or any live API call, so they run in the base venv/CI.
"""

import json
from pathlib import Path

from bq_flywheel_agent.clustering.taxonomy import (
    TITLE_GROUNDING,
    TITLE_HALLUCINATED_ARGS,
    TITLE_RETRY_LOOP,
    TITLE_SCHEMA_VIOLATION,
    TITLE_SLA_BREACH,
)
from bq_flywheel_agent.evaluator.loss_analysis import (
    _adapt_category,
    _adapt_title,
    _cohort_signature,
    _load_cached,
)
from bq_flywheel_agent.models import FailureCategory, FailureCluster, TraceTrajectory

_ALL_TITLES = {
    TITLE_RETRY_LOOP,
    TITLE_SCHEMA_VIOLATION,
    TITLE_HALLUCINATED_ARGS,
    TITLE_GROUNDING,
    TITLE_SLA_BREACH,
}


def test_adapt_category_maps_service_l1_to_geap_enum() -> None:
    assert _adapt_category("Hallucination") is FailureCategory.HALLUCINATION
    assert _adapt_category("Tool Calling") is FailureCategory.TOOL_CALLING
    assert _adapt_category("Instruction Following") is FailureCategory.INSTRUCTION_FOLLOWING
    assert _adapt_category("Tool Output Handling") is FailureCategory.TOOL_OUTPUT_HANDLING
    assert _adapt_category("Tool Quality") is FailureCategory.TOOL_QUALITY
    # Unknown strings fall back by keyword, never crash.
    assert _adapt_category("some novel hallucinated thing") is FailureCategory.HALLUCINATION
    assert isinstance(_adapt_category(""), FailureCategory)


def test_adapt_title_always_resolves_to_a_known_remediation_key() -> None:
    # Known L2 loss patterns map to their titles...
    assert _adapt_title(FailureCategory.TOOL_QUALITY, "Tool retry loop")[0] == TITLE_RETRY_LOOP
    assert _adapt_title(FailureCategory.TOOL_CALLING, "Schema mismatch")[0] == TITLE_SCHEMA_VIOLATION
    assert _adapt_title(FailureCategory.HALLUCINATION, "hallucinated args")[0] == (
        TITLE_HALLUCINATED_ARGS
    )
    # ...and an unmapped L2 still resolves to an existing title (never a novel string), so the
    # reporter's remediation lookup can never silently fall through to a generic default.
    for cat in FailureCategory:
        title, loss = _adapt_title(cat, "totally unrecognized loss pattern xyz")
        assert title in _ALL_TITLES
        assert loss


def test_cohort_signature_is_stable_and_content_sensitive() -> None:
    t1 = TraceTrajectory(trace_id="tr-1", user_query="q", final_output="a")
    t2 = TraceTrajectory(trace_id="tr-2", user_query="q2", final_output="b")
    sig = _cohort_signature([t1, t2], 5)
    assert sig == _cohort_signature([t2, t1], 5)  # order-independent
    assert sig != _cohort_signature([t1], 5)  # cohort change -> new key
    assert sig != _cohort_signature([t1, t2], 3)  # max_clusters change -> new key


def test_cache_round_trip(tmp_path: Path) -> None:
    clusters = [
        FailureCluster(
            cluster_id="FC-01",
            category=FailureCategory.TOOL_CALLING,
            title=TITLE_SCHEMA_VIOLATION,
            root_cause="unquoted column",
            frequency=3,
            exemplar_trace_ids=["tr-a", "tr-b"],
            loss_pattern="Tool Failure",
        )
    ]
    p = tmp_path / "cache.json"
    p.write_text(json.dumps([c.model_dump(mode="json") for c in clusters]), encoding="utf-8")
    loaded = _load_cached(p)
    assert loaded is not None
    assert loaded[0].cluster_id == "FC-01"
    assert loaded[0].exemplar_trace_ids == ["tr-a", "tr-b"]
    assert _load_cached(tmp_path / "missing.json") is None
