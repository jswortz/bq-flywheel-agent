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

The BQ Flywheel Agent automatically categorizes degraded traces into standardized GEAP failure clusters:

```mermaid
mindmap
  root((GEAP Failure Clusters))
    Tool Integration Failures
      Schema Mismatch
      Hallucinated Arguments
      Tool Service Timeout
    Control Flow Failures
      Infinite Reasoning Loop
      Intent Misrouting
      Early Termination
    Context & Model Failures
      Context Window Truncation
      Safety Filter Block
      Grounding Violation
```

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

