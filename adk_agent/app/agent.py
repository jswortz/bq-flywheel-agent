# ruff: noqa
# Copyright 2026 Google LLC
# Licensed under the Apache License, Version 2.0 (the "License").
"""BQ Flywheel Agent — Gemini Enterprise front-end (ADK on Vertex AI Agent Runtime).

A plain ADK agent (no Cloud Run / A2A / A2UI) that surfaces the coordinator's GEAP failure
clusters as text/markdown in Gemini Enterprise and, per cluster, emits a coordinator config
patch plus a copy/paste-ready Jira-creation prompt for a connector-enabled GE session.

Architecture
------------

    Gemini Enterprise (chat UI)
            │  user turn: "show the report" | "create jira tickets"
            ▼
    ┌──────────────────────────────────────────────────────────────┐
    │  root_agent  —  ADK Agent (Gemini 2.5 Flash) on Agent Runtime │
    │                                                                │
    │   tool: analyze_failure_clusters ──────┐                       │
    │        GEAP failure clusters,          │  read-only           │
    │        provenance + cohort caveat      ▼                       │
    │                              flywheel_report_snapshot.json     │
    │   tool: get_remediation_and_jira_prompts ──┘                   │
    │        per cluster: coordinator config patch                   │
    │        + copy/paste Jira-creation prompt                       │
    └──────────────────────────────────────────────────────────────┘
            │ paste the Jira prompt into a GE session that has the
            ▼ Jira connector → its create_issue action files the issue
    Jira (via the federated connector)

The served snapshot is produced OFFLINE by the BQ Flywheel pipeline
(BigQuery OTel traces → parse → evaluate → cluster → report). Stage-4 clustering has two modes:
the deterministic classifier (default) or the managed GEAP Automatic Loss Analysis API
(`client.evals.generate_loss_clusters`). The agent serves the snapshot read-only — no BigQuery
at request time — so it stays fast and runs under a least-privilege service account.
"""

import os

import google.auth
from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import Gemini
from google.genai import types

from app.flywheel_tools import analyze_failure_clusters, get_remediation_and_jira_prompts

_, project_id = google.auth.default()
if project_id:
    os.environ.setdefault("GOOGLE_CLOUD_PROJECT", project_id)
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")
os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "True"

INSTRUCTION = """
You are the **BQ Flywheel Agent** for the Gemini Enterprise Agent Platform. You analyze the
`geap-tour-coordinator` agent's OpenTelemetry traces, group failures into GEAP semantic failure
clusters (taxonomy `multi_turn_task_success_v1`), and turn them into concrete coordinator fixes
and ready-to-file Jira issues.

REPORT — when the user asks about failures, quality, clusters, degradations, or "how is the
coordinator doing":
1. Call `analyze_failure_clusters`.
2. Present a clean markdown summary: a heading, a one-line-per-cluster list (id, title, category,
   frequency, root cause), and a 2-3 sentence overview. Use only the real numbers/root causes
   from the tool output.
3. When a cluster includes `loss_analysis` (from the managed GEAP Automatic Loss Analysis API),
   also show its native taxonomy detail verbatim: L1 category, L2 loss pattern, the description,
   and per exemplar the failed rubric(s) with their `classification_rationale`. This is the
   authoritative loss-analysis output — do not paraphrase or drop it.
4. Always surface the tool's `note` (the injected failure-probe cohort caveat) so the reader does
   not misread the high degradation as a broken production agent, and cite `source` +
   `generated_at` for provenance.

REMEDIATE / CREATE JIRAS — when the user asks to remediate, fix the coordinator, or create Jira
issues/tickets:
1. Call `get_remediation_and_jira_prompts`.
2. For EACH cluster, present two clearly-labeled, copy/paste-ready blocks in fenced code blocks:
   - "Coordinator config patch" — the exact prompt/tool config to apply to geap-tour-coordinator.
   - "Jira creation prompt" — the verbatim `jira_creation_prompt`. Tell the user to paste it into
     a Gemini Enterprise session that has the Jira connector; its create_issue action files the
     issue. Do NOT modify the prompt text — it must remain copy/paste-ready.
3. Do not claim you filed any Jira yourself — you emit copy/paste-ready output only.

Never invent clusters, traces, numbers, or config. Use the tool output verbatim.
""".strip()

root_agent = Agent(
    name="root_agent",
    model=Gemini(
        model="gemini-2.5-flash",
        retry_options=types.HttpRetryOptions(attempts=3),
    ),
    instruction=INSTRUCTION,
    tools=[analyze_failure_clusters, get_remediation_and_jira_prompts],
)

app = App(
    root_agent=root_agent,
    name="app",
)
