"""A2A HTTP server for the BQ Flywheel failure-cluster dashboard (Cloud Run target).

Hosts the deterministic FlywheelReportExecutor (emits A2UI v0.8 DataParts tagged
``application/json+a2ui``) as an A2A service so Gemini Enterprise can render the failure-cluster
report in the canvas. GE cannot render A2UI from A2A agents on Vertex Agent Runtime, so this is
served over HTTP on Cloud Run — the proven GE + A2UI path (party-store-ge-a2ui / geap-tour).

Card: https://<svc>/a2a/app/.well-known/agent-card.json (JSONRPC + A2UI v0.8 extension).
"""

import os

from a2a.server.apps import A2AFastAPIApplication
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import AgentCapabilities, AgentExtension, AgentSkill
from a2a.utils.constants import AGENT_CARD_WELL_KNOWN_PATH
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from vertexai.preview.reasoning_engines.templates.a2a import create_agent_card

from app.agent_executor import FlywheelReportExecutor

APP_NAME = os.getenv("A2A_APP_NAME", "app")
PORT = int(os.getenv("PORT", "8080"))
APP_URL = os.getenv("APP_URL", "").rstrip("/")
RPC_PATH = f"/a2a/{APP_NAME}"
RPC_URL = f"{APP_URL}{RPC_PATH}"

A2UI_EXTENSION_URI = "https://a2ui.org/a2a-extension/a2ui/v0.8"
A2UI_CATALOG_ID = "https://a2ui.org/specification/v0_8/standard_catalog_definition.json"


def _build_agent_card():
    skill = AgentSkill(
        id="show_failure_clusters",
        name="GEAP Failure Cluster Report",
        description=(
            "Analyzes the geap-tour coordinator's OpenTelemetry traces and shows GEAP semantic "
            "failure clusters with root causes and recommended optimization patches."
        ),
        tags=["evaluation", "failure-clusters", "geap", "flywheel", "observability"],
        examples=[
            "Show the report",
            "Show the coordinator's failure clusters",
            "What are the top failure modes and recommended fixes?",
        ],
    )
    card = create_agent_card(
        agent_name="BQ Flywheel Report (A2UI)",
        description=(
            "Renders the BQ Flywheel GEAP failure-cluster report as an interactive A2UI dashboard: "
            "cohort summary, cluster frequencies, rubric metrics, and per-cluster fixes."
        ),
        skills=[skill],
        streaming=False,
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain", "application/json"],
    )
    card.capabilities = AgentCapabilities(
        streaming=False,
        extensions=[
            AgentExtension(
                uri=A2UI_EXTENSION_URI,
                description="Ability to render A2UI",
                required=False,
                params={
                    "supportedCatalogIds": [A2UI_CATALOG_ID],
                    "acceptsInlineCatalogs": True,
                },
            )
        ],
    )
    card.url = RPC_URL
    card.preferred_transport = "JSONRPC"
    return card


_agent_card = _build_agent_card()
_request_handler = DefaultRequestHandler(
    agent_executor=FlywheelReportExecutor(),
    task_store=InMemoryTaskStore(),
)

app = FastAPI(
    title="BQ Flywheel Report (A2UI)",
    description="A2A server hosting the deterministic A2UI GEAP failure-cluster dashboard.",
)

_a2a_app = A2AFastAPIApplication(agent_card=_agent_card, http_handler=_request_handler)
_a2a_app.add_routes_to_app(
    app,
    agent_card_url=f"{RPC_PATH}{AGENT_CARD_WELL_KNOWN_PATH}",
    rpc_url=RPC_PATH,
)

# Serve the pre-rendered branded dashboard PNG. GE displays it via the native A2UI Image
# component (it does not render inline WebFrameSrcdoc HTML). Rendered by scripts/render_panel.py.
_ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
if os.path.isdir(_ASSETS_DIR):
    app.mount("/panels", StaticFiles(directory=_ASSETS_DIR), name="panels")


@app.get("/dashboard")
def dashboard():
    """Serve the interactive Vega-Lite + DataTables dashboard (copy/pasteable analytics)."""
    from fastapi.responses import FileResponse, PlainTextResponse

    path = os.path.join(_ASSETS_DIR, "dashboard.html")
    if os.path.isfile(path):
        return FileResponse(path, media_type="text/html")
    return PlainTextResponse("dashboard not rendered", status_code=404)


@app.get("/tickets.json")
def tickets_json():
    """Jira REST v2 create-issue payloads (import-ready)."""
    from fastapi.responses import FileResponse, PlainTextResponse

    path = os.path.join(_ASSETS_DIR, "tickets.json")
    if os.path.isfile(path):
        return FileResponse(path, media_type="application/json")
    return PlainTextResponse("tickets not rendered", status_code=404)


@app.get("/tickets.csv")
def tickets_csv():
    """Jira CSV importer file."""
    from fastapi.responses import FileResponse, PlainTextResponse

    path = os.path.join(_ASSETS_DIR, "tickets.csv")
    if os.path.isfile(path):
        return FileResponse(path, media_type="text/csv", filename="flywheel_jira_tickets.csv")
    return PlainTextResponse("tickets not rendered", status_code=404)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)
