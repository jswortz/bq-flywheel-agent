# BQ Flywheel — Executive Demo (simpler ADK build)

A plain **Agent-Runtime ADK agent** (no Cloud Run, no A2A service) published in **Gemini
Enterprise** as **"BQ Flywheel Agent"**. It analyzes the coordinator's BigQuery OTel traces,
clusters failures per the GEAP taxonomy, and — for each cluster — emits a **coordinator
prompt/tool-config patch** plus a **copy/paste-ready Jira-creation prompt** to run in another GE
session that has the org's `jira-federated` Jira connector. All screenshots are from the live GE
webapp (`vertexaisearch.cloud.google.com`, project `wortz-project-352116`).

- Agent Runtime: `reasoningEngines/1891944501321138176`  ·  GE agent `8002525091202764379`
- No Cloud Run / A2A / dashboard (intentionally reverted). Deployed with `agents-cli deploy`
  (`--deployment-target agent_runtime`).

## 1. "show the report" → failure-cluster summary (text in the GE chat)
![Report in GE](screenshots/ge_adk_report.png)

## 2. "create jira tickets to fix the coordinator" → config patches + copy/paste Jira prompts
Each cluster returns a **Coordinator config patch** and a **Jira creation prompt**, both in
copy-buttoned code blocks. The agent states it does not file Jira itself — you paste the prompt
into a GE session with the Jira connector.
![Jira flow in GE](screenshots/ge_adk_jira_flow.png)

## 3. The connector the prompt targets
![jira-federated connector](screenshots/ge_jira_connector.png)

## Flow / narrative
1. Simulate traffic → coordinator emits OTel traces → BigQuery.
2. **BQ Flywheel Agent** (Agent Runtime, in GE) clusters the failures and emits, per cluster:
   a **coordinator config patch** (apply to `geap-tour-coordinator`) and a **copy/paste Jira
   creation prompt**.
3. Paste each Jira prompt into a GE session that has the `jira-federated` connector → its
   `create_issue` action files the Jira. Apply the config patch to the coordinator and redeploy.

> The ADK agent (Agent Runtime, service-account identity) cannot borrow the connector's per-user
> OAuth, so it deliberately emits **copy/paste-ready** output for a connector-enabled GE session
> rather than filing Jira directly. Reproduce the report locally with
> `uv run bq-flywheel run --export-json --all-time`.
