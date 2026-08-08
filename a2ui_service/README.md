# BQ Flywheel Report — A2UI service (Gemini Enterprise canvas)

An **A2A + A2UI** Cloud Run service that renders the BQ Flywheel GEAP failure-cluster report as
an interactive canvas inside Gemini Enterprise. This is the **GE-verified A2UI path** (mirrors the
party-store-ge-a2ui / geap-tour recipe): GE only renders A2UI over A2A, and it displays a hosted
**PNG** via a native `Image` component (it does not render inline HTML live).

## Request Flow

```mermaid
sequenceDiagram
    autonumber
    participant GE as Gemini Enterprise
    participant A2A as fast_api_app.py<br/>(A2A server + agent card)
    participant Exec as agent_executor.py<br/>(FlywheelReportExecutor)
    participant Data as report_data.py<br/>(snapshot loader)
    participant UI as ui_builder.py<br/>(+ charts.py)

    GE->>A2A: GET agent-card.json (a2ui v0.8 ext)
    GE->>A2A: message/send ("show the report")
    A2A->>Exec: execute(context)
    Exec->>Data: load_report()
    alt native cluster Button clicked
        Exec->>UI: build_detail_command(report, cluster_id)
    else initial / text turn
        Exec->>UI: build_overview_command(report)
    end
    UI-->>Exec: A2UI command list (Image → hosted PNG)
    Exec-->>GE: DataParts (mimeType=application/json+a2ui)<br/>+ echoed X-A2A-Extensions
    GE->>A2A: GET /panels/*.png
    A2A-->>GE: rendered dashboard PNG
```

## Layout
- `app/fast_api_app.py` — A2A server + agent card (declares the a2ui v0.8 extension, JSONRPC).
- `app/agent_executor.py` — deterministic executor: emits `application/json+a2ui` DataParts
  (artifact `"response"`, echoes `X-A2A-Extensions`); handles drill-down actions.
- `app/ui_builder.py` — builds the A2UI command list + the dashboard HTML.
- `app/report_data.py` — loads the packaged flywheel report snapshot.
- `app/flywheel_report_snapshot.json` — latest real-data flywheel report.
- `app/assets/*.png` — pre-rendered dashboard panels (served at `/panels/...`).
- `scripts/render_panel.py` — renders the dashboard HTML → PNG (Playwright).

## Deploy
```bash
uv run --with playwright python scripts/render_panel.py            # (re)render panel PNGs
gcloud run deploy bq-flywheel-ui --source . --region us-central1 --allow-unauthenticated
gcloud run services update bq-flywheel-ui --region us-central1 \
  --update-env-vars APP_URL=https://bq-flywheel-ui-in2bk2mdwa-uc.a.run.app
agents-cli publish gemini-enterprise \
  --agent-card-url https://bq-flywheel-ui-in2bk2mdwa-uc.a.run.app/a2a/app/.well-known/agent-card.json \
  --gemini-enterprise-app-id projects/679926387543/locations/global/collections/default_collection/engines/gemini-enterprise-17634901_1763490144996 \
  --display-name "BQ Flywheel Report (A2UI)"
```

> Cloud Run's buildpack no longer offers Python 3.12 — `.python-version` targets `3.13`.
