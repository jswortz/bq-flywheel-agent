# BQ Flywheel Agent — Architecture

Diagrams for the BQ Flywheel Agent and the closed-loop quality flywheel it runs on the
Gemini Enterprise Agent Platform (GEAP). All diagrams are Mermaid (render on GitHub).
See [`CLOSED_LOOP.md`](./CLOSED_LOOP.md) for deployed resource IDs and commands.

---

## 1. Closed-loop quality flywheel (end-to-end)

```mermaid
flowchart LR
    subgraph SIM["1. Simulate"]
        USIM["ADK User Simulation<br/>generate_conversation_scenarios<br/>+ adversarial prompts"]
    end
    subgraph COORD["2. Coordinator (Agent Engine)"]
        CO["geap-tour-coordinator<br/>travel / expense + MCP tools"]
    end
    subgraph BQ["3. Telemetry (BigQuery)"]
        T1[("geap_telemetry.otel_spans_v1<br/>OTel span-tree")]
        T2[("geap_workshop_logs<br/>gen_ai_*_operation_details")]
    end
    subgraph FLY["4. BQ Flywheel Agent (Agent Runtime + GE)"]
        AN["Ingest → Parse → Evaluate<br/>→ Cluster → Report"]
        UI["A2UI dashboard in<br/>Gemini Enterprise"]
    end
    subgraph OPT["5. Improve & Redeploy"]
        REC["Optimization patches<br/>(prompt / tool / fallback)"]
        V2["coordinator_v2 (shadow)<br/>redeployed + published to GE"]
    end

    USIM -->|"stream_query"| CO
    CO -->|"OTel traces"| T2
    CO -->|"purpose-built PRD cohort"| T1
    T2 -.->|"ETL normalize<br/>etl_coordinator_traces.py"| T1
    T1 --> AN
    AN --> UI
    AN --> REC
    REC --> V2
    V2 -.->|"next cohort"| CO
    UI -.->|"visible to operators"| OPT
```

---

## 2. Analysis pipeline (module view)

```mermaid
flowchart TD
    CLI["cli.py<br/>bq-flywheel run"]
    subgraph ING["ingester/"]
        BQI["BQTraceIngester<br/>bigquery.py"]
        RED["PIIRedactor<br/>redactor.py"]
    end
    PAR["TrajectoryParser<br/>parser/span_tree.py"]
    subgraph EVAL["evaluator/"]
        ENG["RubricEvaluator<br/>engine.py"]
        MET["metrics.py<br/>tool_accuracy · sla ·<br/>groundedness · custom_rubric"]
        JUD["build_genai_client<br/>judge.py (Vertex Gemini)"]
    end
    subgraph CLU["clustering/"]
        FA["GEAPFailureClusterAnalyzer<br/>failure_analyzer.py"]
        TAX["taxonomy.py<br/>shared titles + loss patterns"]
    end
    REP["FlywheelReporter<br/>reporter/feedback_generator.py"]
    OUT["flywheel_evaluation_report<br/>.md / .json"]

    CLI --> BQI --> RED
    BQI -->|"RawOTelSpan[]"| PAR
    PAR -->|"TraceTrajectory[]"| ENG
    ENG --> MET
    JUD -.->|"injected client<br/>(temp 0.0)"| MET
    ENG -->|"EvaluationResult[]"| FA
    TAX --- FA
    FA -->|"FailureCluster[]"| REP
    TAX --- REP
    REP --> OUT
    OUT -.->|"data models"| MODELS["models.py<br/>Pydantic schema + GEAP FailureCategory"]
```

---

## 3. Deployment topology on GEAP

```mermaid
flowchart TB
    subgraph GE["Gemini Enterprise App<br/>gemini-enterprise-17634901_1763490144996"]
        GA1["BQ Flywheel Agent<br/>agent 10272321298872311885"]
        GA2["coordinator_agent<br/>agent 3686131016255017939"]
        GA3["GEAP Coordinator v2<br/>agent 3653814507242605162"]
    end
    subgraph AR["Vertex AI Agent Runtime (us-central1)"]
        RE1["bq-flywheel-ge<br/>reasoningEngines/8312107245114490880"]
        RE2["coordinator_agent<br/>reasoningEngines/5895016748914049024"]
        RE3["coordinator_agent_v2<br/>reasoningEngines/6479142196774699008"]
    end
    subgraph DATA["BigQuery + MCP (Cloud Run)"]
        OTEL[("geap_telemetry.otel_spans_v1")]
        LOGS[("geap_workshop_logs.gen_ai_*")]
        MCP["search / booking / expense<br/>MCP servers"]
    end

    GA1 -->|":streamQuery (ADK)"| RE1
    GA2 -->|":streamQuery (ADK)"| RE2
    GA3 -->|":streamQuery (ADK)"| RE3
    RE1 -->|"BigQuery read"| OTEL
    RE2 --> MCP
    RE3 --> MCP
    RE2 -->|"OTel export"| LOGS
    RE3 -->|"OTel export"| LOGS
    RE1 -->|"Gemini judge (Vertex)"| VERTEX["gemini-2.5-pro / flash"]
```

---

## 4. GEAP failure-cluster taxonomy (multi_turn_task_success_v1)

```mermaid
mindmap
  root((GEAP Failure Clusters))
    Tool Quality
      Tool Failure
        Infinite Reasoning Loop and Tool Retry
        Tool Service Timeout 504/503
    Hallucination
      Hallucination of Action
        Hallucinated Tool Arguments
    Tool Calling
      Tool Failure
        Tool Parameter Schema Violation
        Tool Execution Error
    Tool Output Handling
      Grounding Violation
        Reasoning Grounding and Goal Completion
    Instruction Following
      SLA / Efficiency Violation
        SLA Target Latency Exceeded
```

---

## 5. Failure classification decision flow

```mermaid
flowchart TD
    S["Degraded trajectory"] --> D{"Duplicate tool call<br/>OR timeout keyword?"}
    D -->|yes| C1["Tool Quality<br/>Infinite Reasoning Loop and Tool Retry"]
    D -->|no| E{"Tool error present?"}
    E -->|"schema/syntax/unquoted"| C2["Tool Calling<br/>Tool Parameter Schema Violation"]
    E -->|"invalid/unknown param, hallucin"| C3["Hallucination<br/>Hallucinated Tool Arguments"]
    E -->|"other tool error"| C4["Tool Calling<br/>Tool Execution Error"]
    E -->|"no tool error"| F{"SLA breached only?"}
    F -->|yes| C5["Instruction Following<br/>SLA Target Latency Exceeded"]
    F -->|no| C6["Tool Output Handling<br/>Grounding Violation"]
```

> Ordering matters: tool-error subclassification runs **before** the SLA-only path because
> schema/hallucination traces also breach the 5s SLA. Duplicate detection has no size gate
> (real loop traces have exactly two identical calls).
