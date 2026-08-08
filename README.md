# BQ Flywheel Agent (`bq-flywheel-agent`)

The **BQ Flywheel Agent** is an autonomous evaluation, telemetry-trace processing, and
failure-clustering agent deployed on the **Gemini Enterprise Agent Platform (GEAP)** as a plain
**ADK agent on Vertex AI Agent Runtime** (no Cloud Run, no A2A service).

It analyzes historical BigQuery (BQ) OpenTelemetry (OTel) traces emitted by an adjacent
coordinator agent (the `geap-tour` coordinator), evaluates execution trajectories against custom
rubrics, and groups failures into **GEAP failure clusters** per the
[GEAP Evaluation spec](https://docs.cloud.google.com/gemini-enterprise-agent-platform/optimize/evaluation/view-results)
(taxonomy `multi_turn_task_success_v1`). Inside Gemini Enterprise it answers as text/markdown, and
for each cluster it emits a **coordinator config patch** plus a **copy/paste-ready Jira-creation
prompt**.

---

## What ships (the deployed agent)

A single ADK agent, deployed to Agent Runtime and published to Gemini Enterprise:

| Resource | ID |
| :--- | :--- |
| Gemini Enterprise app | `…/engines/<GE_APP_ID>` |
| **BQ Flywheel Agent** (Agent Runtime, ADK) | `reasoningEngines/<REASONING_ENGINE_ID>` |
| BQ Flywheel Agent (Gemini Enterprise agent) | `<GE_AGENT_ID>` |
| Runtime identity (least-privilege SA) | `bq-flywheel-runtime@<PROJECT_ID>.iam.gserviceaccount.com` (`roles/aiplatform.user` + `roles/logging.logWriter`) |
| Coordinator under analysis | `reasoningEngines/<COORDINATOR_REASONING_ENGINE_ID>` → GE agent `<COORDINATOR_GE_AGENT_ID>` |
| Analysis table | `geap_telemetry.otel_spans_v1` |

The agent exposes **two tools**:

| Tool | Purpose |
| :--- | :--- |
| `analyze_failure_clusters` | Returns the latest GEAP failure-cluster report (clusters, counts, avg composite, root causes, per-cluster recommendations) with a source/`generated_at` provenance line and the injected-cohort caveat. |
| `get_remediation_and_jira_prompts` | Per cluster: a **coordinator config patch** (`PROMPT_REFINEMENT` / `TOOL_SCHEMA_PATCH` / `FALLBACK_RULE`) and a verbatim **Jira-creation prompt** to paste into a GE session that has the `jira-federated` connector. |

Both tools read the **same** packaged report snapshot, so the report and the generated Jira
tickets never disagree on cluster count or headline metrics.

> **Why copy/paste Jira instead of a direct integration?** The ADK agent runs on Agent Runtime
> under a service-account identity and cannot borrow the GE `jira-federated` connector's per-user
> OAuth. So it deliberately emits **copy/paste-ready** output: paste each Jira-creation prompt into
> a connector-enabled GE session and that session's `create_issue` action files the issue. See
> [`docs/DEMO.md`](./docs/DEMO.md).

---

## Agent Architecture

The deployed agent ([`adk_agent/app/agent.py`](./adk_agent/app/agent.py)) is a single ADK
`root_agent` (Gemini 2.5 Flash) with two tools. It serves a packaged report snapshot **read-only**
— no BigQuery at request time — so it stays fast and runs under a least-privilege service account.
(An ASCII version of this diagram lives at the top of `app/agent.py`.)

```mermaid
flowchart TB
    User["Gemini Enterprise chat<br/>user turn: 'show the report' | 'create jira tickets'"]
    subgraph RT["Vertex AI Agent Runtime"]
        Root["root_agent · ADK Agent<br/>(Gemini 2.5 Flash)"]
        T1["tool: analyze_failure_clusters"]
        T2["tool: get_remediation_and_jira_prompts"]
    end
    Snap[("flywheel_report_snapshot.json<br/>served read-only")]
    JiraSess["GE session with<br/>jira-federated connector"]
    Jira[("Jira")]

    User --> Root
    Root --> T1 --> Snap
    Root --> T2 --> Snap
    T2 -. "copy/paste Jira prompt" .-> JiraSess
    JiraSess -. "create_issue" .-> Jira

    classDef ge fill:#e8f0fe,stroke:#1a73e8,color:#202124;
    classDef data fill:#e6f4ea,stroke:#137333,color:#202124;
    class User,Root,T1,T2,JiraSess ge;
    class Snap,Jira data;
```

- `analyze_failure_clusters` → the GEAP failure-cluster report (clusters, counts, root causes,
  provenance, injected-cohort caveat, and — when produced by the managed loss-analysis API — the
  full native `loss_analysis` detail: L1/L2 categories, description, per-example failed rubrics).
- `get_remediation_and_jira_prompts` → per cluster, a coordinator config patch + a copy/paste
  Jira-creation prompt. Both tools read the **same** snapshot, so report and tickets never disagree.

---

## Closed-Loop Architecture

The agent operates as a **continuous quality flywheel**: the `geap-tour` coordinator emits OTel
spans → the flywheel ingests, evaluates, and clusters failures → per-cluster coordinator patches
and copy/paste Jira prompts flow back out, surfaced inside Gemini Enterprise.

```mermaid
flowchart LR
    subgraph GE["🏢 Gemini Enterprise Agent Platform"]
        Coord["🤖 geap-tour<br/>ADK Coordinator Agent"]
        FW["♻️ BQ Flywheel Agent<br/>(ADK · Agent Runtime)"]
        Jira["🎫 GE session w/<br/>jira-federated connector"]
    end

    subgraph GCP["☁️ Google Cloud"]
        BQ[("📊 BigQuery<br/>otel_spans_v1")]
        Gemini["✨ Gemini 2.5 Pro<br/>LLM-as-a-Judge"]
        Pipe["5-Stage Pipeline<br/>(CLI / cron, offline)"]
    end

    Coord -- "1 stream OTel spans" --> BQ
    BQ -- "2 query historic traces" --> Pipe
    Pipe <-- "3 score trajectories" --> Gemini
    Pipe -- "4 report snapshot" --> FW
    FW -- "5 text report + config patches" --> Coord
    FW -- "6 copy/paste Jira prompts" --> Jira

    classDef ge fill:#e8f0fe,stroke:#1a73e8,color:#202124;
    classDef gcp fill:#e6f4ea,stroke:#137333,color:#202124;
    classDef fw fill:#fef7e0,stroke:#f29900,color:#202124;
    class Coord,FW,Jira ge;
    class BQ,Gemini,Pipe gcp;
```

The agent serves a **report snapshot** produced offline by the pipeline; it performs no BigQuery
read at request time (hence the tight runtime SA). Regenerate the snapshot with the CLI
(`uv run bq-flywheel run --export-json --all-time`).

---

## Upstream Pipeline — Structure, Tools & Functionality

The report the agent serves is produced by a deterministic **5-stage pipeline** orchestrated by the
CLI (`bq-flywheel run`) or a GEAP Agent Runtime trigger (nightly cron, Pub/Sub, or on-demand). Each
stage is a self-contained component exported from `bq_flywheel_agent`.

```mermaid
flowchart TD
    subgraph Triggers["⏱️ Triggers"]
        CLI["CLI · bq-flywheel run<br/>--all-time --no-llm --mock"]
        Cron["Cron / Pub/Sub / On-demand"]
    end

    subgraph Stage1["1 · Ingester"]
        Ing["<b>BQTraceIngester</b><br/>fetch_raw_spans()<br/>generate_mock_spans()"]
        Redact["<b>PIIRedactor</b> (guardrail)<br/>redact emails · SSN · cards · tokens"]
    end

    subgraph Stage2["2 · Parser"]
        Parse["<b>TrajectoryParser</b><br/>parse_spans() · build_trajectory()<br/>reconstructs span parent→child trees"]
    end

    subgraph Stage3["3 · Evaluator"]
        Eval["<b>RubricEvaluator</b><br/>evaluate_batch() · smart sampling<br/>weighted composite score 0.0–1.0"]
        M1["tool_accuracy"]
        M2["sla_bounds"]
        M3["groundedness ⚖️LLM"]
        M4["custom_rubric ⚖️LLM"]
    end

    subgraph Stage4["4 · Clusterer"]
        Clust["<b>GEAPFailureClusterAnalyzer</b><br/>analyze_failures() · _classify_failure()<br/>groups degraded traces (score &lt; 0.70)"]
    end

    subgraph Stage5["5 · Reporter"]
        Rep["<b>FlywheelReporter</b><br/>generate_recommendations()<br/>render_markdown() · render_json()"]
    end

    Out["📄 flywheel_evaluation_report.md / .json<br/>→ agent snapshot · coordinator patches"]

    CLI --> Ing
    Cron --> Ing
    Ing --> Redact --> Parse --> Eval
    Eval --- M1 & M2 & M3 & M4
    Eval --> Clust --> Rep --> Out

    classDef stage fill:#fef7e0,stroke:#f29900,color:#202124;
    classDef metric fill:#e8f0fe,stroke:#1a73e8,color:#202124;
    classDef trig fill:#f1f3f4,stroke:#5f6368,color:#202124;
    classDef out fill:#e6f4ea,stroke:#137333,color:#202124;
    class Ing,Redact,Parse,Eval,Clust,Rep stage;
    class M1,M2,M3,M4 metric;
    class CLI,Cron trig;
    class Out out;
```

### Component & Tool Reference

| # | Component (tool) | Module | Key methods | Functionality |
| :-- | :--- | :--- | :--- | :--- |
| 1 | **BQTraceIngester** | `ingester/bigquery.py` | `fetch_raw_spans()`, `generate_mock_spans()` | Queries `otel_spans_v1` for the target agent over a time window (or all-time); falls back to synthetic spans in `--mock` mode. |
| 1a | **PIIRedactor** (guardrail) | `ingester/redactor.py` | `redact_text()`, `redact_data()` | Strips emails, phones, SSNs, credit cards, and bearer/API tokens from payloads before any LLM sees them. |
| 2 | **TrajectoryParser** | `parser/span_tree.py` | `parse_spans()`, `build_trajectory()` | Groups flat spans by `trace_id` and rebuilds parent→child span trees into canonical `TraceTrajectory` models. |
| 3 | **RubricEvaluator** | `evaluator/engine.py` + `metrics.py` | `evaluate_batch()`, `evaluate_trajectory()` | Scores each trajectory on 4 metrics and computes a weighted composite; smart-samples healthy traces, always evaluates errors. |
| 4 | **GEAPFailureClusterAnalyzer** | `clustering/failure_analyzer.py` | `analyze_failures()`, `_classify_failure()` | Buckets degraded traces (composite `< 0.70` or `ERROR`) into GEAP failure categories with root causes and exemplars. |
| 5 | **FlywheelReporter** | `reporter/feedback_generator.py` | `build_report()`, `generate_recommendations()`, `render_markdown()`/`render_json()` | Emits actionable prompt/tool/fallback patches and renders the Markdown + JSON flywheel report. |

### Evaluation Rubrics (Stage 3)

```mermaid
flowchart LR
    T["TraceTrajectory"] --> M1 & M2 & M3 & M4
    M1["① tool_accuracy<br/>schema & retry checks · w=0.35"] --> C
    M2["② sla_bounds<br/>latency vs SLA target · w=0.15"] --> C
    M3["③ groundedness<br/>Gemini judge · w=0.35"] --> C
    M4["④ custom_rubric<br/>Gemini judge · w=0.15"] --> C
    C{"Composite<br/>&lt; 0.70?"} -->|yes| D["⚠️ degraded → clusterer"]
    C -->|no| H["🟢 healthy"]

    classDef m fill:#e8f0fe,stroke:#1a73e8,color:#202124;
    classDef d fill:#fce8e6,stroke:#d93025,color:#202124;
    classDef h fill:#e6f4ea,stroke:#137333,color:#202124;
    class M1,M2,M3,M4 m;
    class D d;
    class H h;
```

> The two LLM metrics degrade gracefully to deterministic rule-based fallbacks when no
> `google-genai` client is configured, so the pipeline runs fully offline (`--no-llm` / `--mock`).

---

## Failure Cluster Taxonomy (Stage 4)

Degraded trajectories are classified into the five real GEAP `multi_turn_task_success_v1`
categories (a deterministic, error-signature classifier — see
[`clustering/failure_analyzer.py`](./src/bq_flywheel_agent/clustering/failure_analyzer.py)), each
mapped to a remediation action type:

```mermaid
flowchart TD
    D["⚠️ Degraded trace"] --> Class{_classify_failure}
    Class -->|"duplicate call / retry loop / timeout"| TQ["🔁 Tool Quality<br/>Infinite Reasoning Loop / Tool Retry"]
    Class -->|"hallucinated tool arguments"| HA["🧠 Hallucination<br/>Hallucination of Action"]
    Class -->|"schema violation / tool error"| TC["🔧 Tool Calling<br/>Schema Violation / Execution Error"]
    Class -->|"grounding / goal completion"| TOH["📤 Tool Output Handling<br/>Grounding Violation"]
    Class -->|"SLA / latency only"| IF["⏱️ Instruction Following<br/>SLA Target Latency Exceeded"]
    TQ --> R1["PROMPT_REFINEMENT / FALLBACK_RULE"]
    HA --> R2["FALLBACK_RULE"]
    TC --> R3["TOOL_SCHEMA_PATCH"]
    TOH --> R4["FALLBACK_RULE"]
    IF --> R5["PROMPT_REFINEMENT"]

    classDef cat fill:#fef7e0,stroke:#f29900,color:#202124;
    classDef rec fill:#f3e8fd,stroke:#9334e6,color:#202124;
    class TQ,HA,TC,TOH,IF cat;
    class R1,R2,R3,R4,R5 rec;
```

See [`ARCHITECTURE.md`](./ARCHITECTURE.md) §4–5 for the taxonomy mindmap and the full
classification decision flow (ordering: tool-error subclassification runs before the SLA-only path;
duplicate detection has no size gate).

---

## Generate a failure-cluster report from real data

The flywheel queries the OTel span table (`geap_telemetry.otel_spans_v1`), scores each
trajectory against the `geap_tour_*` rubrics with the Gemini LLM-as-a-judge (temperature `0.0`),
groups failures into **GEAP semantic clusters**, and emits actionable optimization patches. This is
also how the agent's served snapshot is regenerated.

```bash
# Real data + live Gemini judge, all-time window (repeatable)
./scripts/generate_report.sh
# equivalently:
uv run bq-flywheel run --export-json --all-time

# Fully offline / deterministic (heuristic scoring, no LLM calls)
uv run bq-flywheel run --export-json --all-time --no-llm

# Offline demo against synthetic mock traces (no BigQuery)
uv run bq-flywheel run --export-json --mock
```

Outputs `flywheel_evaluation_report.md` and `flywheel_evaluation_report.json`. The cluster
**structure** is deterministic (4 clusters on the current real cohort: Tool Quality, Hallucination,
Tool Calling, and an LLM-judge-only Tool Output Handling grounding violation); a real run never
silently falls back to mock data (a BigQuery failure exits non-zero). Per-trace composite scores
under the live LLM judge can drift ±~0.02 across runs (model non-determinism at temp 0), so the
demo serves a committed snapshot for stable, reproducible numbers.

### Flags

| Flag | Effect |
| :--- | :--- |
| `--all-time` | Ignore the `--hours` window; analyze all traces for the agent (reproducible) |
| `--no-llm` | Disable the Gemini judge; deterministic heuristic scoring only |
| `--mock` | Use synthetic mock traces instead of BigQuery |
| `--export-json` | Also write the structured JSON report |
| `--use-vertex-loss-analysis` | Cluster with the **managed GEAP Automatic Loss Analysis API** (`client.evals.generate_loss_clusters`) instead of the deterministic clusterer (see below) |
| `--no-loss-cache` | Force a fresh managed loss-analysis run, ignoring the on-disk cache |

### Clustering: deterministic (default) vs. managed GEAP Automatic Loss Analysis

Stage 4 supports two clusterers:

- **Deterministic (default)** — an error-signature classifier (`clustering/failure_analyzer.py`).
  Repeatable (variance 0), offline-capable, instant. Best for reproducible demos + CI.
- **Managed Vertex API** (`--use-vertex-loss-analysis`) — the GEAP **Automatic Loss Analysis**
  service via `vertexai.Client(location="global").evals.generate_loss_clusters`
  (`google-cloud-aiplatform`; install the `vertex` extra: `uv sync --extra vertex`). It converts
  each degraded trajectory into Vertex multi-turn `AgentData`, runs the
  `multi_turn_task_success_v1` autorater, and returns a service-generated loss taxonomy, which is
  adapted back onto the five GEAP `FailureCategory` values + our remediation titles.

  ```bash
  uv sync --extra vertex
  uv run bq-flywheel run --use-vertex-loss-analysis --all-time --export-json
  ```

  This API is **experimental**, **`global`-region only**, **billable**, and non-deterministic (a
  live autorater pass), so results are cached under `.flywheel_cache/` keyed by cohort content
  (bypass with `--no-loss-cache`). It gracefully falls back to the deterministic clusterer if the
  dependency/API is unavailable. The agent's served snapshot in this repo is generated by this
  managed API.

---

## Deploy to Gemini Enterprise (Agent Runtime, ADK)

The deployable ADK app lives in [`adk_agent/`](./adk_agent/) (a self-contained `agents-cli`
project: `app/agent.py` exposes `root_agent` + `app`; the pipeline is vendored under
`adk_agent/bq_flywheel_agent/`).

```bash
cd adk_agent
# Deploy to Agent Runtime under the least-privilege runtime SA (no Cloud Run)
uv run agents-cli deploy \
  --service-account bq-flywheel-runtime@<PROJECT_ID>.iam.gserviceaccount.com \
  --no-confirm-project
# Publish (or re-publish) to Gemini Enterprise as an ADK agent
uv run agents-cli publish gemini-enterprise --registration-type adk \
  --agent-runtime-id projects/<PROJECT_NUMBER>/locations/us-central1/reasoningEngines/<REASONING_ENGINE_ID> \
  --gemini-enterprise-app-id projects/<PROJECT_NUMBER>/locations/global/collections/default_collection/engines/<GE_APP_ID> \
  --display-name "BQ Flywheel Agent"
```

Verify the deployed agent (async path is the one GE uses):

```python
from vertexai import agent_engines
e = agent_engines.get("projects/<PROJECT_NUMBER>/locations/us-central1/reasoningEngines/<REASONING_ENGINE_ID>")
for ev in e.async_stream_query(message="show the report", user_id="demo"):
    print(ev)
```

---

## Tooling & Development Guidelines

* **Build Tool:** `uv`
* **Linter & Formatter:** `ruff`

### Quickstart

1. **Set up virtual environment:**
   ```bash
   uv venv && source .venv/bin/activate
   ```
2. **Sync dependencies:**
   ```bash
   uv sync
   ```
3. **Run the flywheel offline (synthetic traces):**
   ```bash
   uv run bq-flywheel run --mock --export-json
   ```
4. **Run against BigQuery traces:**
   ```bash
   uv run bq-flywheel run --all-time --export-json
   ```
5. **Lint, format & test:**
   ```bash
   uv run ruff check .
   uv run ruff format .
   uv run pytest
   ```

---

## Key Artifacts

* [PRODUCT_DESIGN_DOC.md](./PRODUCT_DESIGN_DOC.md) — Product Design Document & Architecture Specification.
* [docs/DEMO.md](./docs/DEMO.md) — Executive demo walkthrough with live Gemini Enterprise screenshots.
* [ARCHITECTURE.md](./ARCHITECTURE.md) — Architecture diagrams (pipeline, closed loop, deployment topology, failure taxonomy).
* [flywheel_evaluation_report.md](./flywheel_evaluation_report.md) — Latest failure-cluster report generated from real BigQuery OTel traces.

---

## Project Structure

```
bq-flywheel-agent/
├── PRODUCT_DESIGN_DOC.md          # Product Design Document
├── README.md                     # Project overview & setup
├── ARCHITECTURE.md · docs/DEMO.md
├── pyproject.toml                # Build & dependency config (uv & ruff)
├── scripts/
│   └── generate_report.sh        # Repeatable real-data report entrypoint
├── src/
│   └── bq_flywheel_agent/        # Core evaluation pipeline package
│       ├── cli.py                # `bq-flywheel run` orchestrator
│       ├── config.py             # Env-driven Settings
│       ├── models.py             # Pydantic data models + GEAP taxonomy
│       ├── ingester/             # 1 · BQ trace ingest + PII redaction guardrail
│       ├── parser/               # 2 · span-tree → TraceTrajectory reconstruction
│       ├── evaluator/            # 3 · rubric metrics + Gemini judge (engine/metrics/judge)
│       ├── clustering/           # 4 · GEAP failure-cluster analyzer + taxonomy
│       └── reporter/             # 5 · optimization patches + report rendering
├── adk_agent/                    # Deployable ADK agent (Agent Runtime): app/ + vendored pipeline
│   ├── app/agent.py              #   root_agent + App; 2 tools
│   ├── app/flywheel_tools.py     #   analyze_failure_clusters + get_remediation_and_jira_prompts
│   ├── app/jira.py               #   coordinator patches + copy/paste Jira-creation prompts
│   └── app/flywheel_report_snapshot.json
├── docs/screenshots/            # Live GE demo screenshots
└── tests/                        # pytest suite per stage
```
