# ruff: noqa
# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License").
# BQ Flywheel Agent — Gemini Enterprise front-end.
#
# An ADK agent that surfaces the coordinator's GEAP failure clusters interactively in
# Gemini Enterprise, rendering them as an A2UI dashboard (a2ui.org, v0.9) via the
# SendA2uiToClientToolset, and proposing coordinator optimization patches.

import os

import google.auth
from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.models import Gemini
from google.genai import types

from a2ui.adk.send_a2ui_to_client_toolset import SendA2uiToClientToolset
from a2ui.basic_catalog.provider import BasicCatalog
from a2ui.inference_formats.direct_json import DirectJsonFormat
from a2ui.schema.common_modifiers import remove_strict_validation
from a2ui.schema.constants import VERSION_0_9

from app.flywheel_tools import analyze_failure_clusters, get_remediation_and_jira_prompts

_, project_id = google.auth.default()
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", project_id or "wortz-project-352116")
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")
os.environ["GOOGLE_GENAI_USE_VERTEXAI"] = "True"

# A2UI catalog + examples for the SendA2uiToClientToolset. The toolset injects the A2UI
# JSON schema into the system instruction; the model calls the tool to render UI surfaces.
_fmt = DirectJsonFormat(
    version=VERSION_0_9,
    catalogs=[BasicCatalog.get_config(version=VERSION_0_9)],
    accepts_inline_catalogs=True,
    schema_modifiers=[remove_strict_validation],
)
_catalog = _fmt.get_selected_catalog()
try:
    _examples = _fmt.load_examples(_catalog)
except Exception:
    _examples = ""

_a2ui_toolset = SendA2uiToClientToolset(
    a2ui_enabled=True,
    a2ui_catalog=_catalog,
    a2ui_examples=_examples,
)

INSTRUCTION = """
You are the **BQ Flywheel Agent** for the Gemini Enterprise Agent Platform. You analyze the
`geap-tour-coordinator` agent's OpenTelemetry traces, group failures into GEAP semantic failure
clusters (taxonomy `multi_turn_task_success_v1`), and turn them into concrete coordinator fixes
and ready-to-file Jira issues.

REPORT — when the user asks about failures, quality, clusters, degradations, or "how is the
coordinator doing":
1. Call `analyze_failure_clusters`.
2. Where the client supports it, render a compact A2UI summary (heading + one line per cluster:
   id, title, category, frequency, root cause). Otherwise present the same as clean text.
3. Give a 2-3 sentence text summary (this is an injected failure-probe cohort, so degradation is
   intentionally high). Use only the real numbers/root causes from the tool.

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
    tools=[analyze_failure_clusters, get_remediation_and_jira_prompts, _a2ui_toolset],
)

app = App(
    root_agent=root_agent,
    name="app",
)
