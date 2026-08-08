# BQ Flywheel — Executive Demo Walkthrough

The **BQ Flywheel Agent** is deployed and live in **Gemini Enterprise** (app
`gemini-enterprise-1763490144996`). It analyzes the coordinator agent's BigQuery OTel traces,
clusters failures per the GEAP taxonomy, and turns them into **actionable Jira tickets** that
interface with the org's **`jira-federated`** Jira Cloud connector. All screenshots below are from
the live environment (`vertexaisearch.cloud.google.com`, project `wortz-project-352116`).

## 1. The agent is live in the Gemini Enterprise webapp
End users pick **"BQ Flywheel Report (A2UI)"** from the Agents list.

![GE webapp — agent available](screenshots/ge_webapp_home.png)

## 2. "show the report" → interactive GEAP failure-cluster canvas (A2UI)
The agent renders a rich canvas in the chat: cohort KPIs (13/13 degraded, avg composite 0.279),
a cluster-frequency chart colored by GEAP category, and the rubric metric summary.

![A2UI report canvas in GE](screenshots/ge_chat_report_a2ui.png)

## 3. "create jira tickets" → actionable remediation tickets
One ticket per failure cluster — Bug, priority, labels, component, **root cause**, **evidence**
(exemplar traces + composite scores + tool errors), **remediation steps**, and **acceptance
criteria** — copy/pasteable, with import links (`/tickets.json` REST, `/tickets.csv`).

![Jira remediation tickets in GE](screenshots/ge_chat_jira_tickets.png)

## 4. Our Jira connector (create_issue enabled)
Tickets interface with the **`jira-federated`** connector → Jira instance `https://jwortz.atlassian.net`.
Connector state **Active**, Action state **Active** (`create_issue`, `update_issue`, `create_comment`).

![jira-federated connector](screenshots/ge_jira_connector.png)

## 5. Interactive analytics dashboard (Vega-Lite + DataTables)
For deep exploration: click a cluster bar to cross-filter its traces, hover for tool errors, and
export every value (Copy · CSV · Excel). Hosted at `/dashboard`.

![Interactive dashboard](screenshots/flywheel_dashboard.png)

---

### The closed loop
Simulate user traffic → coordinator emits OTel traces → BigQuery → **BQ Flywheel** clusters the
failures and files Jira tickets via the connector → the coordinator is improved and redeployed
(shadow `coordinator_agent_v2`) → re-run shows the improvement. See [CLOSED_LOOP.md](../CLOSED_LOOP.md)
and [ARCHITECTURE.md](../ARCHITECTURE.md).

> Filing to Jira is gated on `JIRA_EMAIL` / `JIRA_API_TOKEN` / `JIRA_PROJECT_KEY` (Atlassian API
> token for `jwortz.atlassian.net`); until set, the agent returns import-ready tickets + a graceful
> dry-run. The GE-native alternative is to attach the connector's `create_issue` action to a GE
> no-code agent.
