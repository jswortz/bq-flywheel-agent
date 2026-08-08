# Product Design Document: BQ Flywheel Agent for Gemini Enterprise Agent Platform (GEAP)

**Document Status:** Approved Design  
**Author:** AI Systems Engineering & Architecture  
**Target Platform:** Gemini Enterprise Agent Platform (GEAP) — Agent Runtime  
**Gemini Enterprise Instance ID:** `gemini-enterprise-1763490144996`  
**Adjacent Component:** [`geap-tour`](https://github.com/jswortz/geap-tour) Coordinator Agent (ADK)  
**Primary Integration:** BigQuery OpenTelemetry (OTel) Traces & GEAP Failure Clusters  

---

## 1. Executive Summary & Vision

### 1.1 Problem Statement
In production multi-agent environments deployed on the **Gemini Enterprise Agent Platform (GEAP)** instance `gemini-enterprise-1763490144996`, coordinator agents—such as the ADK-based coordinator agent in the adjacent [`geap-tour`](https://github.com/jswortz/geap-tour) repository—handle complex, multi-turn user intent routing, sub-agent delegation, and tool execution. While OpenTelemetry (OTel) traces are routinely exported to BigQuery, turning thousands of raw execution spans into actionable optimizations remains a manual and error-prone process.

Without automated feedback mechanisms:
* Agent degradation (tool schema errors, hallucinated arguments, loop lockups) goes unnoticed until user failure rates spike.
* Evaluation rubrics defined in notebooks (such as those in [`geap-tour`](https://github.com/jswortz/geap-tour)) are executed ad-hoc rather than continuously.
* Root cause analysis across high-volume trace datasets is slow and fragmented.

### 1.2 Vision & Core Objective
The **BQ Flywheel Agent** is an autonomous evaluation and optimization agent deployed directly on **GEAP Agent Runtime**. It operates as a continuous quality flywheel that:
1. Ingests historical OTel execution traces from BigQuery exported by the [`geap-tour`](https://github.com/jswortz/geap-tour) coordinator agent.
2. Evaluates execution trajectories against custom telemetry metrics and rubrics modeled after the [`geap-tour`](https://github.com/jswortz/geap-tour) evaluation notebook standard.
3. Groups failing or degraded traces into semantic **Failure Clusters** in alignment with [GEAP Evaluation & Failure Cluster Specifications](https://docs.cloud.google.com/gemini-enterprise-agent-platform/optimize/evaluation/view-results).
4. Delivers automated, actionable optimization recommendations (prompt refinements, tool signature corrections, fallback rules) back to the [`geap-tour`](https://github.com/jswortz/geap-tour) coordinator agent.

---

## 2. Platform Architecture & Integration

### 2.1 System Architecture

```mermaid
flowchart TD
    subgraph GEAP["Gemini Enterprise Agent Platform (GEAP)"]
        subgraph AdjacentRepo["geap-tour Coordinator Repository"]
            CoordAgent["ADK Coordinator Agent"]
        end

        subgraph BQFlywheelRepo["bq-flywheel-agent Repository"]
            subgraph Runtime["GEAP Agent Runtime"]
                Ingester["1. BQ OTel Trace Ingester"]
                TrajectoryParser["2. Trajectory & Span Tree Parser"]
                RubricEvaluator["3. Rubric Evaluation Engine"]
                ClusterEngine["4. GEAP Failure Cluster Analyzer"]
                FlywheelReporter["5. Optimization & Feedback Generator"]
            end
        end

        subgraph GCPInfra["Google Cloud Infrastructure"]
            BQTraceStore[("BigQuery OTel Export Table<br/>otel_spans_v1")]
            VertexEval["Vertex AI Evaluation API"]
            GEAPDashboard["GEAP Evaluation & Failure Clusters UI"]
        end
    end

    CoordAgent -- "1. Stream OTel Spans" --> BQTraceStore
    Ingester -- "2. Query Historic Traces" --> BQTraceStore
    Ingester --> TrajectoryParser
    TrajectoryParser -- "3. Reconstructed Agent Spans" --> RubricEvaluator
    RubricEvaluator -- "4. Custom Rubric Scores (geap-tour standard)" --> VertexEval
    RubricEvaluator --> ClusterEngine
    ClusterEngine -- "5. Semantic Failure Clusters" --> GEAPDashboard
    ClusterEngine --> FlywheelReporter
    FlywheelReporter -- "6. System Prompt & Tool Fixes" --> CoordAgent
```

### 2.2 Component Roles & Responsibilities

| Component | Responsibility | Tech Stack / Protocol |
| :--- | :--- | :--- |
| **ADK Coordinator Agent** ([`geap-tour`](https://github.com/jswortz/geap-tour)) | Executes incoming user requests, manages tool calls, exports OTel spans to BigQuery. | Python ADK, OpenTelemetry SDK, BigQuery Exporter |
| **BQ OTel Trace Ingester** | Queries historic BQ trace spans for designated time windows or evaluation cohorts. | `google-cloud-bigquery`, SQL GoogleSQL |
| **Trajectory & Span Tree Parser** | Reconstructs span parent-child trees into complete agent decision trajectories (Prompts, Tool Calls, Model Outputs). | OpenTelemetry Span Models, Pydantic |
| **Rubric Evaluation Engine** | Evaluates agent behavior using custom rubrics (Tool Accuracy, Groundedness, SLA Bounds) from the [`geap-tour`](https://github.com/jswortz/geap-tour) notebook standard. | Gemini 2.5/3.6 LLM-as-a-Judge, `google-genai` |
| **GEAP Failure Cluster Analyzer** | Groups low-scoring or anomalous execution trajectories into failure clusters per GEAP Evaluation standards. | GEAP Cluster API, Semantic Vector Embeddings |
| **Flywheel Reporter** | Produces structured evaluation reports and automated prompt/tool optimization patches. | Markdown, JSON Schema |

---

## 3. Data Integration & BigQuery OTel Schema Specification

### 3.1 BigQuery OTel Trace Schema (`otel_spans_v1`)
The [`geap-tour`](https://github.com/jswortz/geap-tour) coordinator agent writes telemetry spans to BigQuery. The **BQ Flywheel Agent** parses the following canonical table structure:

```sql
CREATE TABLE IF NOT EXISTS `geap_telemetry.otel_spans_v1` (
    trace_id STRING OPTIONS(description="Unique OpenTelemetry trace identifier"),
    span_id STRING OPTIONS(description="Unique OpenTelemetry span identifier"),
    parent_span_id STRING OPTIONS(description="Parent span ID for hierarchical reconstruction"),
    name STRING OPTIONS(description="Name of the span (e.g. adk.agent.step, adk.tool.call)"),
    kind STRING OPTIONS(description="SpanKind: INTERNAL, CLIENT, SERVER"),
    start_time TIMESTAMP OPTIONS(description="Span start timestamp"),
    end_time TIMESTAMP OPTIONS(description="Span end timestamp"),
    attributes ARRAY<STRUCT<key STRING, value STRING>> OPTIONS(description="Span attributes key-value pairs"),
    events ARRAY<STRUCT<name STRING, timestamp TIMESTAMP, attributes ARRAY<STRUCT<key STRING, value STRING>>>> OPTIONS(description="Events during span execution"),
    status STRUCT<code STRING, description STRING> OPTIONS(description="Span status: OK, ERROR")
);
```

### 3.2 Trajectory Reconstruction Logic
1. **Trace Cohort Extraction:** Filter spans where `attributes['agent.name'] = 'geap-tour-coordinator'` within a specified time range `[T_start, T_end]`.
2. **Span Tree Assembly:**
   - Root Span (`adk.workflow.run`): Holds global trace ID, initial user prompt, and final response.
   - Intermediate Spans (`adk.agent.step`): Capture agent thought reasoning, system prompts, and model hyper-parameters.
   - Leaf Spans (`adk.tool.call`): Capture tool signature, arguments passed, execution response, and error status.
3. **Canonical Trajectory Data Model:**

```python
from pydantic import BaseModel, Field
from typing import Any


class ToolCallSpan(BaseModel):
    tool_name: str
    arguments: dict[str, Any]
    output: str | None = None
    is_error: bool = False
    error_message: str | None = None
    latency_ms: float


class AgentStepSpan(BaseModel):
    step_number: int
    system_instruction: str
    prompt: str
    model_response: str
    tool_calls: list[ToolCallSpan] = Field(default_factory=list)


class TraceTrajectory(BaseModel):
    trace_id: str
    session_id: str
    start_time: str
    end_time: str
    user_query: str
    final_output: str
    steps: list[AgentStepSpan]
    total_latency_ms: float
    total_tokens: int
```

---

## 4. Telemetry Rubrics & Custom Metric Evaluation Engine

The evaluation framework directly implements and operationalizes the custom metrics defined in the [`geap-tour`](https://github.com/jswortz/geap-tour) evaluation notebook.

### 4.1 Core Rubric Metrics

```mermaid
graph LR
    Sub1["1. Tool Call Trajectory Accuracy"]
    Sub2["2. Groundedness & Compliance"]
    Sub3["3. SLA & Token Bounding"]
    Sub4["4. Custom Domain Rubric (Judge)"]

    Sub1 --> MetricScore["Composite Trajectory Score (0.0 - 1.0)"]
    Sub2 --> MetricScore
    Sub3 --> MetricScore
    Sub4 --> MetricScore
```

#### Metric 1: Tool Call Trajectory & Schema Compliance (`geap_tour_tool_accuracy`)
* **Objective:** Verifies that the coordinator agent selects the correct ADK tool, adheres to JSON schema constraints, and passes non-hallucinated arguments.
* **Scoring Rules:**
  - `1.0`: Correct tool selected, valid parameters, execution succeeded without retry.
  - `0.5`: Correct tool selected, but schema violation occurred requiring self-correction retry.
  - `0.0`: Incorrect tool selected, invalid parameters causing execution crash, or hallucinated arguments.

#### Metric 2: Reasoning Groundedness & Goal Completion (`geap_tour_groundedness`)
* **Objective:** Ensures the final response generated by the [`geap-tour`](https://github.com/jswortz/geap-tour) coordinator is strictly derived from tool outputs and user query context without hallucinating facts.
* **Scoring Rules:**
  - Evaluated via Gemini LLM-as-a-Judge against a 1–5 scale, normalized to `[0.0, 1.0]`.

#### Metric 3: Latency & Token Efficiency (`geap_tour_sla_bounds`)
* **Objective:** Penalizes trajectories with unnecessary multi-step reasoning loops or context size bloat.
* **Formula:**
  $$\text{SLA\_Score} = \max\left(0, 1 - \frac{\text{Latency}_{\text{observed}} - \text{SLA}_{\text{target}}}{\text{SLA}_{\text{target}}}\right)$$

#### Metric 4: Custom Domain Rubrics (Judge Specification)
Prompt template configured per the [`geap-tour`](https://github.com/jswortz/geap-tour) notebook standard:

```yaml
rubric_name: "geap_tour_coordinator_rubric"
judge_model: "gemini-2.5-pro"
system_instruction: |
  You are an expert evaluator assessing a coordinator agent's historic execution trajectory.
  Evaluate the trajectory against the following criteria:
  1. Did the agent correctly interpret the user's intent?
  2. Were tool calls invoked with correct parameter types?
  3. Did the agent handle errors gracefully if a tool returned an exception?
  
  Output a JSON object with:
  - score: Float between 0.0 and 1.0
  - reasoning: Detailed explanation of pass/fail criteria
  - failure_mode: Null if passed, or failure classification string if failed.
```

---

## 5. GEAP Failure Clustering & Iterative Trace Analysis

In alignment with the [GEAP Evaluation & View Results Specification](https://docs.cloud.google.com/gemini-enterprise-agent-platform/optimize/evaluation/view-results), the agent performs automated **Failure Clustering** to identify systemic failure patterns across thousands of trace executions.

### 5.1 Failure Cluster Taxonomy

The BQ Flywheel Agent categorizes degraded traces into the five **GEAP
`multi_turn_task_success_v1`** failure categories (the taxonomy used by the GEAP evaluation
dashboard), each with a characteristic loss pattern:

```mermaid
mindmap
  root((GEAP multi_turn_task_success_v1))
    Tool Quality
      Infinite Reasoning Loop and Tool Retry
      Tool Service Timeout 504/503
    Hallucination
      Hallucination of Action
      Hallucinated Tool Arguments
    Tool Calling
      Tool Parameter Schema Violation
      Tool Execution Error
    Tool Output Handling
      Grounding Violation / Goal Completion
    Instruction Following
      SLA / Latency Target Exceeded
```

> **Implementation note.** The `FailureCategory` enum implements exactly these five GEAP categories
> (see `src/bq_flywheel_agent/models.py` + `clustering/taxonomy.py`). Categories map to remediation
> action types: `TOOL_SCHEMA_PATCH` (Tool Calling), `PROMPT_REFINEMENT` (Tool Quality / Instruction
> Following), and `FALLBACK_RULE` (Hallucination / Tool Output Handling).

### 5.2 Failure Clustering Workflow

```mermaid
sequenceDiagram
    autonumber
    participant Ingester as BQ Ingester
    participant Rubric as Rubric Engine
    participant Cluster as GEAP Failure Clusterer
    participant GEAPUI as GEAP Evaluation Dashboard
    participant Feedback as Flywheel Feedback Loop

    Ingester->>Rubric: Pass reconstructed TraceTrajectories
    Rubric->>Rubric: Calculate Metric Scores & Identify De-scored Traces (Score < 0.7)
    Rubric->>Cluster: Send Failed Trajectories + Error Logs
    Cluster->>Cluster: Generate Trace Error Embeddings
    Cluster->>Cluster: Run DBSCAN / K-Means Semantic Clustering
    Cluster->>Cluster: Summarize Failure Clusters & Root Causes
    Cluster->>GEAPUI: Export Failure Clusters & Exemplar Spans
    Cluster->>Feedback: Generate Prompt Refinement & Tool Patch Recommendations
```

> **Implementation note.** At the current real-data scale (tens of traces) the clusterer uses a
> **deterministic error-signature classifier** (`clustering/failure_analyzer.py`) — inspecting real
> tool errors, duplicate-call/retry patterns, ordering, and SLA breaches to assign the GEAP category
> above — rather than embedding + DBSCAN/K-Means. This is repeatable (no clustering-hyperparameter
> drift) and directly traceable to root causes. Semantic embedding + density clustering (5.2 steps 3–4)
> is the intended scale-out path once trace volume reaches the thousands.

### 5.3 Iterative Trace Analysis Algorithm
1. **Cohort Selection:** Pull all traces for [`geap-tour`](https://github.com/jswortz/geap-tour) coordinator agent over the target window (e.g. past 24 hours / 7 days).
2. **Batch Scoring:** Compute composite rubric scores for every trace.
3. **Failure Filtering:** Isolate traces where `composite_score < 0.70` or `status.code == 'ERROR'`.
4. **Semantic Embedding Generation:** Generate vector embeddings for trace failure context (System Prompt + Failed Step + Error Traceback).
5. **Cluster Aggregation:** Group vector embeddings into distinct semantic clusters:
   - *Cluster ID:* `FC-01`
   - *Title:* Tool Parameter Hallucination on BigQuery Join
   - *Frequency:* 142 occurrences (34% of overall failures)
   - *Exemplar Trace IDs:* `tr-8f92a10c`, `tr-3b19e482`
   - *Root Cause:* Coordinator agent passes unquoted column names containing special characters.
6. **Remediation Recommendation Generation:** Formulate specific system prompt modifications or tool schema docstring enhancements for [`geap-tour`](https://github.com/jswortz/geap-tour).

---

## 6. GEAP Agent Runtime Deployment & Operational Specifications

### 6.1 Agent Runtime Configuration
The BQ Flywheel Agent is deployed as a managed service on **GEAP Agent Runtime**.

* **GEAP Instance ID:** `gemini-enterprise-1763490144996`
* **Service Name:** `bq-flywheel-agent`
* **Runtime Container Base:** Python 3.11 with `uv` managed environment
* **Service Account Roles Required:**
  - `roles/bigquery.dataViewer` (Read access to `otel_spans_v1`)
  - `roles/bigquery.jobUser` (Execute analysis queries)
  - `roles/aiplatform.user` (Vertex AI Evaluation & Gemini LLM Judge)
  - `roles/geap.evaluationsWriter` (Publish evaluation results and failure clusters)

### 6.2 Trigger Modes & Execution Schedules
1. **Scheduled Batch Evaluation (Cron):** Runs nightly (e.g. `0 2 * * *`) to evaluate the previous day's historic trace cohort and publish cluster reports.
2. **Event-Driven Batch Trigger:** Triggered automatically via Pub/Sub when a new trace table partition arrives in BigQuery.
3. **On-Demand Analysis (API/CLI):** Executed on demand by developers running hyper-parameter tuning or evaluating a new prompt release for [`geap-tour`](https://github.com/jswortz/geap-tour).

---

## 7. Development, Build & Quality Standards

Per mandatory workspace guidelines, the codebase strictly enforces:

### 7.1 Build & Package Management (`uv`)
* All package management, virtual environment creation, and dependency resolution are handled exclusively via `uv`.
* `pyproject.toml` defines project dependencies and build backend.
* Commands:
  ```bash
  uv venv
  uv lock
  uv run <command>
  ```

### 7.2 Linting & Formatting (`ruff`)
* All codebase files must pass `ruff` linting and formatting with zero warnings/errors before deployment.
* Configured in `pyproject.toml`:
  ```toml
  [tool.ruff]
  line-length = 100
  target-version = "py311"

  [tool.ruff.lint]
  select = ["E", "F", "I", "W"]
  ```

---

## 8. Non-Functional Requirements & Guardrails

1. **Scalability & Latency:** Capable of processing >100,000 trace spans in BigQuery within <5 minutes (<300s) using partitioned GoogleSQL queries and batching.
2. **Cost Optimization:** Implements smart sampling for LLM-as-a-judge scoring (evaluating 100% of error/failed traces and a 10% stratified sample of successful traces).
3. **Security & Privacy:** Redacts PII/PHI attributes (emails, credentials, SSNs, phone numbers) from trace payloads prior to passing payloads to LLM evaluation models or generating cluster summaries.
4. **Determinism:** Sets evaluation model temperature to `0.0` for repeatable rubric scoring across continuous flywheel iterations (score variance $\le 0.01$).

---

## 9. Functional Testing Specification

Testing is split into an **offline, deterministic** core suite and an **integration** suite that
requires the `google-adk` runtime + Vertex credentials.

### 9.1 Core pipeline suite (`tests/`, offline)
Run with `uv run pytest`. Covers each of the 5 stages: BQ ingest + PII redaction guardrail, span-tree
trajectory reconstruction, the 4 rubric metrics + weighted composite, the GEAP failure classifier
(asserting the taxonomy produces distinct categories rather than collapsing to one cluster), and the
reporter's recommendation/patch generation. No BigQuery or LLM access; the Gemini judge is disabled.

### 9.2 ADK agent suite (`adk_agent/tests/`)
Run with `cd adk_agent && uv run pytest`.
* **Unit (offline)** — `tests/unit/test_flywheel_tools.py`: drives the two agent tools against the
  packaged snapshot and asserts (a) `analyze_failure_clusters` returns the cluster set with provenance
  (`source`, `generated_at`) and the injected-cohort caveat, (b) `get_remediation_and_jira_prompts`
  returns well-formed per-cluster items, (c) **the report and Jira tools agree on cluster count**
  (regression guard against a self-contradicting session), (d) each Jira-creation prompt is
  copy/paste-ready (project key, `Bug`, component, root cause, config patch, evidence, acceptance),
  and (e) the sanitizer neutralizes prompt-injection lead-ins in trace-derived fields.
* **Integration (needs creds)** — `tests/integration/`: drives the `show the report` demo turn through
  the ADK `Runner`, asserting a non-empty text answer **and** that the agent calls
  `analyze_failure_clusters`; plus `async_stream_query` and feedback registration on `AgentEngineApp`.

### 9.3 Reproducibility & live verification
* `uv run bq-flywheel run --export-json --all-time` regenerates the report from real BigQuery traces;
  the cluster **structure** is deterministic. Per-trace composite scores under the live LLM judge can
  drift ±~0.02 (model non-determinism at temp 0), so the served snapshot is committed for stable demo
  numbers — a documented deviation from NFR 8.4's `≤ 0.01` variance target.
* Post-deploy, verify the deployed engine with `async_stream_query` (the path Gemini Enterprise uses)
  on the two demo prompts before any demo.

---

## 10. Deployed Agent: Gemini Enterprise Front-End & Remediation Handoff

The agent users invoke inside Gemini Enterprise is a plain **ADK agent on Vertex AI Agent Runtime**
(`reasoningEngines/1891944501321138176`, GE agent `8002525091202764379`) — no Cloud Run, no A2A, no
A2UI. GE renders the ADK `:streamQuery` path as text/markdown, which fits this agent's output.

* **Runtime identity:** a dedicated least-privilege service account
  (`bq-flywheel-runtime@…`, `roles/aiplatform.user` + `roles/logging.logWriter`). Both tools serve a
  packaged report snapshot, so **no BigQuery access is required at request time**; the snapshot is
  regenerated offline by the pipeline (§9.3) under developer/CI credentials.
* **Tools:** `analyze_failure_clusters` (the report) and `get_remediation_and_jira_prompts` (per
  cluster: a coordinator config patch + a copy/paste-ready Jira-creation prompt). Both read the same
  snapshot for consistency (§9.2c).
* **Jira handoff (why copy/paste, not a direct integration):** the Agent-Runtime service-account
  identity cannot borrow the GE `jira-federated` connector's per-user OAuth, so the agent emits
  copy/paste-ready Jira-creation prompts to run in a connector-enabled GE session (whose `create_issue`
  action files the issue). Trace-derived fields in those prompts are sanitized and framed as literal
  data before landing in that write-capable session.

See [`CLOSED_LOOP.md`](./CLOSED_LOOP.md) and [`docs/DEMO.md`](./docs/DEMO.md) for resource IDs,
commands, and the live GE walkthrough.

