# BQ Flywheel — Closed-Loop Quality Flywheel on Gemini Enterprise

End-to-end, this repo implements the PRD agent and closes the quality loop on the
**Gemini Enterprise Agent Platform (GEAP)** for the `geap-tour` coordinator:

```
ADK user simulation ─▶ coordinator (Agent Engine) ─▶ OTel traces ─▶ BigQuery
        ▲                                                                │
        │                                                                ▼
  coordinator config patches ◀─ remediations ◀─ GEAP failure clusters (BQ Flywheel Agent, in GE)
        + copy/paste Jira prompts ─▶ GE session with jira-federated connector ─▶ Jira issues
```

## Deployed resources (project `wortz-project-352116`, region `us-central1`)

| Component | Resource |
| :--- | :--- |
| Gemini Enterprise app | `…/engines/gemini-enterprise-17634901_1763490144996` |
| **BQ Flywheel Agent** (Agent Runtime, ADK) | `reasoningEngines/1891944501321138176` — GE agent `8002525091202764379` |
| Runtime identity (least-privilege SA) | `bq-flywheel-runtime@wortz-project-352116.iam.gserviceaccount.com` (`roles/aiplatform.user` + `roles/logging.logWriter`) |
| Coordinator (under analysis) | `reasoningEngines/5895016748914049024` → GE agent `3686131016255017939` |
| Jira connector (in a GE session) | `jira-federated_1782320633397` → `jwortz.atlassian.net` |
| Analysis table | `geap_telemetry.otel_spans_v1` |
| Coordinator telemetry sink | `geap_workshop_logs.gen_ai_client_inference_operation_details_*` |

## Phase 1 — Analysis engine + repeatable report  (this repo)
Fixed the single-cluster collapse (deterministic GEAP `multi_turn_task_success_v1` taxonomy
classifier) and wired the live Gemini judge (`gemini-2.5-pro`, temp 0.0). Reproduce:
```bash
./scripts/generate_report.sh          # real data + live judge → flywheel_evaluation_report.{md,json}
```
Result on real data: **4 GEAP failure clusters** — Tool Quality/retry-loop, Hallucination,
Tool Calling/schema, and (LLM-judge only) a Tool Output Handling grounding violation on the
"successful"-looking `tr-live-001` (answered a listing request without calling a tool). The cluster
structure is deterministic; the demo serves a committed snapshot for stable numbers.

## Phase 2 — Flywheel agent in GE (single ADK agent, Agent Runtime)

One GE registration: a plain **ADK agent on Agent Runtime** (no Cloud Run, no A2A, no A2UI). GE
renders the ADK `:streamQuery` path as **text/markdown**, which is the right fit for this agent's
output (a cluster report and copy/paste-ready remediation blocks). The agent has two tools —
`analyze_failure_clusters` and `get_remediation_and_jira_prompts` — that read the **same** report
snapshot, so the report and the generated Jira tickets always agree.

```bash
cd adk_agent
# Deploy to Agent Runtime under the least-privilege runtime SA
uv run agents-cli deploy \
  --service-account bq-flywheel-runtime@wortz-project-352116.iam.gserviceaccount.com \
  --no-confirm-project
# Publish to Gemini Enterprise as an ADK agent
uv run agents-cli publish gemini-enterprise --registration-type adk \
  --agent-runtime-id projects/679926387543/locations/us-central1/reasoningEngines/1891944501321138176 \
  --gemini-enterprise-app-id projects/679926387543/locations/global/collections/default_collection/engines/gemini-enterprise-17634901_1763490144996 \
  --display-name "BQ Flywheel Agent"
```

**Demo turns in GE** (see [`docs/DEMO.md`](./docs/DEMO.md)):
- `show the report` → the failure-cluster summary as text (with the injected-cohort caveat + provenance).
- `create jira tickets to fix the coordinator` → per cluster, a **coordinator config patch** and a
  **Jira-creation prompt**, both in copy-buttoned code blocks. The agent states it does not file
  Jira itself.

## Phase 3 — Remediate: coordinator patches + copy/paste Jira

Each failure cluster maps to a concrete coordinator fix (`PROMPT_REFINEMENT`, `TOOL_SCHEMA_PATCH`,
or `FALLBACK_RULE`) applied to `geap-tour-coordinator`, plus a Jira-creation prompt. Because the
Agent-Runtime agent (service-account identity) **cannot borrow the connector's per-user OAuth**, it
emits copy/paste-ready output rather than filing Jira directly:

1. Copy each **Jira-creation prompt** into a Gemini Enterprise session that has the
   `jira-federated` connector → its `create_issue` action files the issue in `jwortz.atlassian.net`.
2. Apply each **coordinator config patch** to `geap-tour-coordinator` and redeploy.
3. Re-run the flywheel over new traffic to confirm the cluster's frequency drops (acceptance
   criteria are embedded in each ticket).

## Phase 4 — User traffic simulation against the coordinator
ADK user simulation (`client.evals.generate_conversation_scenarios` + `agent_engines.stream_query`)
plus adversarial prompts feed fresh traffic to the coordinator; traces export to BigQuery.
```bash
uv run python scripts/run_user_simulation.py 4
```
`scripts/etl_coordinator_traces.py` normalizes the coordinator's own
`geap_workshop_logs.gen_ai_*` telemetry into the PRD's canonical `geap_telemetry.otel_spans_v1`
span-tree shape for re-analysis, closing the loop.

## Note on telemetry sources
The PRD analysis table `geap_telemetry.otel_spans_v1` (span-tree schema) is the flywheel's
canonical source. The live coordinator's own telemetry lands in
`geap_workshop_logs.gen_ai_client_inference_operation_details_*` (flattened `gen_ai_*`), a
different shape; `scripts/etl_coordinator_traces.py` is the bridge.
