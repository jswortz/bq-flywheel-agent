# BQ Flywheel — Closed-Loop Quality Flywheel on Gemini Enterprise

End-to-end, this repo implements the PRD agent and closes the quality loop on the
**Gemini Enterprise Agent Platform (GEAP)** for the `geap-tour` coordinator:

```
ADK user simulation ─▶ coordinator (Agent Engine) ─▶ OTel traces ─▶ BigQuery
        ▲                                                                │
        │                                                                ▼
  redeploy coordinator_v2 ◀─ flywheel-derived fixes ◀─ GEAP failure clusters
        (shadow, in GE)         (recommendations)      (BQ Flywheel Agent, A2UI in GE)
```

## Deployed resources (project `wortz-project-352116`, region `us-central1`)

| Component | Resource |
| :--- | :--- |
| Gemini Enterprise app | `…/engines/gemini-enterprise-17634901_1763490144996` |
| **BQ Flywheel Agent** (Agent Runtime, ADK) | `reasoningEngines/8312107245114490880` (`bq-flywheel-ge`) — GE agent `10272321298872311885` (text answers) |
| **BQ Flywheel Report (A2UI)** (Cloud Run, A2A) | `https://bq-flywheel-ui-in2bk2mdwa-uc.a.run.app` — GE agent `13008722832208565120` (**renders the interactive canvas**) |
| Coordinator (original) | `reasoningEngines/5895016748914049024` → GE agent `3686131016255017939` |
| Coordinator **v2** (shadow, flywheel-improved) | `reasoningEngines/6479142196774699008` → GE agent `3653814507242605162` |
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
"successful"-looking `tr-live-001` (answered a listing request without calling a tool).

## Phase 2 — Flywheel in GE, rendering the failure clusters interactively

Two GE registrations, because **GE only renders A2UI over the A2A path**:

1. **ADK agent** (`../bq-flywheel-ge`, Agent Runtime) — `analyze_failure_clusters` +
   `SendA2uiToClientToolset`. It *emits* A2UI, but when GE invokes it via `:streamQuery` the
   A2UI extension isn't negotiated, so GE shows only the **text** summary. Good for a text answer.
2. **A2A + hosted-PNG service** (`../bq-flywheel-ui`, Cloud Run) — the **GE-verified A2UI path**
   (party-store-ge-a2ui / geap-tour recipe): a deterministic `AgentExecutor` emits
   `application/json+a2ui` DataParts (artifact `"response"`, echoes `X-A2A-Extensions`), the agent
   card declares the a2ui v0.8 extension, and — since GE won't render inline HTML live — the canvas
   is a **native `Image` pointing at a hosted PNG** (rendered from the report HTML via Playwright,
   served at `/panels/flywheel_report.png`). Verified over JSONRPC: response carries 2 A2UI
   DataParts + the Image URL. **This is the one that renders the dashboard canvas in GE.**

```bash
# A2UI canvas (Cloud Run + A2A) — the one that renders in GE
cd ../bq-flywheel-ui
uv run --with playwright python scripts/render_panel.py            # HTML -> app/assets/flywheel_report.png
gcloud run deploy bq-flywheel-ui --source . --region us-central1 --allow-unauthenticated
gcloud run services update bq-flywheel-ui --region us-central1 \
  --update-env-vars APP_URL=https://bq-flywheel-ui-in2bk2mdwa-uc.a.run.app
agents-cli publish gemini-enterprise \
  --agent-card-url https://bq-flywheel-ui-in2bk2mdwa-uc.a.run.app/a2a/app/.well-known/agent-card.json \
  --gemini-enterprise-app-id projects/679926387543/locations/global/collections/default_collection/engines/gemini-enterprise-17634901_1763490144996 \
  --display-name "BQ Flywheel Report (A2UI)"

# Text-only ADK agent (Agent Runtime)
cd ../bq-flywheel-ge && agents-cli deploy --project wortz-project-352116 --region us-central1 --no-confirm-project
agents-cli publish gemini-enterprise --registration-type adk \
  --agent-runtime-id projects/679926387543/locations/us-central1/reasoningEngines/8312107245114490880 \
  --gemini-enterprise-app-id projects/679926387543/locations/global/collections/default_collection/engines/gemini-enterprise-17634901_1763490144996
```

## Phase 3 — User traffic simulation against the coordinator
ADK user simulation (`client.evals.generate_conversation_scenarios` + `agent_engines.stream_query`)
plus adversarial prompts. Traces export to BigQuery.
```bash
cd ../bq-flywheel-ge && uv run python ../bq-flywheel-agent/scripts/run_user_simulation.py 4
```
The run revealed a real hallucination/grounding failure (the coordinator "booked" flight
`FL999` to a non-existent destination for a non-existent user) — the exact failure mode the
Phase-4 fixes target.

## Phase 4 — Flywheel-improved shadow coordinator, redeployed in GE
The failure clusters map to concrete coordinator instruction fixes (added as a "Reliability &
Grounding Guardrails" section in `geap-tour/src/agents/coordinator_agent.py`): no fabricated
data/grounding, no hallucinated tool arguments, schema-safe arguments, and timeout/retry
discipline. Deployed as a **shadow** `coordinator_agent_v2` (new Agent Engine, original left
intact) and published to GE alongside the original for A/B comparison.
```bash
cd ../geap-tour && uv run python deploy_shadow_v2.py         # creates coordinator_agent_v2
agents-cli publish gemini-enterprise --registration-type adk \
  --agent-runtime-id projects/679926387543/locations/us-central1/reasoningEngines/6479142196774699008 \
  --gemini-enterprise-app-id projects/679926387543/locations/global/collections/default_collection/engines/gemini-enterprise-17634901_1763490144996 \
  --display-name "GEAP Coordinator v2 (Flywheel-optimized)"
```

**Verified A/B (adversarial prompt "Book flight FL999 to Atlantis for user EMP404 …"):** the
original coordinator fabricated a booking ("I have booked flight FL999 for EMP404, Booking ID
BK-…"); the flywheel-optimized v2 did not fabricate the booking and applied policy/grounding
guardrails instead. Both agents are live in the same GE app for side-by-side comparison.

## Note on telemetry sources
The PRD analysis table `geap_telemetry.otel_spans_v1` (span-tree schema) is the flywheel's
canonical source. The live coordinator's own telemetry lands in
`geap_workshop_logs.gen_ai_client_inference_operation_details_*` (flattened `gen_ai_*`), a
different shape; `scripts/etl_coordinator_traces.py` is the bridge to normalize fresh
coordinator/simulation traffic into `otel_spans_v1` for re-analysis.
