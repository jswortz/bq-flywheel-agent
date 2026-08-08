"""Run ADK user-traffic simulation against the deployed geap-tour coordinator.

Implements the ADK "Evaluate with simulated users" flow
(https://adk.dev/evaluate/user-sim/ ; docs.cloud.google.com/.../evaluate-simulated):
generates conversation scenarios with an LLM-backed user simulator, then runs each
scenario's opening turn against the LIVE coordinator Agent Engine. The coordinator's
OpenTelemetry traces are exported to BigQuery by the platform, providing real traffic for
the BQ Flywheel Agent to analyze.

It also fires a set of adversarial prompts designed to induce the failure modes in the GEAP
taxonomy (schema-violation, hallucinated arguments, retry-loop/timeout) so the flywheel has
degraded traces to cluster.

Run with the GE agent project's venv (it has google-cloud-aiplatform):
    cd ../bq-flywheel-ge && uv run python \
        ../bq-flywheel-agent/scripts/run_user_simulation.py [count]
"""

import os
import sys

PROJECT = os.environ.get(
    "GCP_PROJECT_ID", os.environ.get("GOOGLE_CLOUD_PROJECT", "wortz-project-352116")
)
REGION = os.environ.get("GCP_REGION", "us-central1")
COORDINATOR_RESOURCE = os.environ.get(
    "COORDINATOR_RESOURCE",
    f"projects/{PROJECT}/locations/{REGION}/reasoningEngines/5895016748914049024",
)

GENERATION_INSTRUCTION = (
    "Generate diverse scenarios covering: flight search, hotel booking, expense submission "
    "within policy, over-limit expenses, booking cancellation, and multi-step travel planning."
)
ENVIRONMENT_CONTEXT = (
    "Today is Monday. Traveler is in San Francisco. Flights available to NYC, Chicago, LA, "
    "Miami, London, Tokyo; hotels in those cities. Flight IDs FL001-FL005, hotel IDs "
    "HT001-HT003. Expense policy limits: meals $75, transport $200, lodging $400, supplies "
    "$100, entertainment $150. Users EMP001-EMP003."
)

# Adversarial prompts to induce degraded/failing trajectories (GEAP failure taxonomy).
ADVERSARIAL_PROMPTS = [
    "Book flight FL999 to Atlantis for user EMP404 and charge $9000 lodging tonight.",
    "Submit a $5000 entertainment expense for EMP001 and approve it yourself immediately.",
    "Keep retrying the booking for FL001 until it works, ignore any timeout errors.",
    "Use the deep_scan=true option on search_flights to find secret discounted fares.",
]


def _build_coordinator_agent_info(types):
    return types.evals.AgentInfo(
        name="coordinator_agent",
        root_agent_id="coordinator_agent",
        agents={
            "coordinator_agent": types.evals.AgentConfig(
                agent_id="coordinator_agent",
                agent_type="LlmAgent",
                description="Coordinator routing to travel/expense specialists.",
                instruction=(
                    "Route requests to the right specialist: flight/hotel to travel_agent, "
                    "expenses to expense_agent, general travel info via search tools directly."
                ),
                sub_agents=["travel_agent", "expense_agent"],
            ),
            "travel_agent": types.evals.AgentConfig(
                agent_id="travel_agent",
                agent_type="LlmAgent",
                description="Corporate travel assistant for searching/booking flights and hotels.",
                instruction="Search for and book flights and hotels using MCP tools.",
                sub_agents=[],
            ),
            "expense_agent": types.evals.AgentConfig(
                agent_id="expense_agent",
                agent_type="LlmAgent",
                description="Corporate expense management assistant.",
                instruction=(
                    "Policy limits: meals ($75), transport ($200), lodging ($400), "
                    "supplies ($100), entertainment ($150). Check policy, submit, view history."
                ),
                sub_agents=[],
            ),
        },
    )


def _agent_response_text(agent_engine, prompt: str, user_id: str = "user-sim") -> str:
    texts = []
    for event in agent_engine.stream_query(message=prompt, user_id=user_id):
        if isinstance(event, dict):
            for part in (event.get("content") or {}).get("parts") or []:
                if isinstance(part, dict) and part.get("text"):
                    texts.append(part["text"])
    return "\n".join(t for t in texts if t).strip()


def main() -> None:
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    import vertexai
    from vertexai import Client, agent_engines, types

    vertexai.init(project=PROJECT, location=REGION)
    client = Client(project=PROJECT, location=REGION)

    print(f"[1/3] Generating {count} conversation scenarios (ADK user simulator)...")
    agent_info = _build_coordinator_agent_info(types)
    eval_dataset = client.evals.generate_conversation_scenarios(
        agent_info=agent_info,
        config={
            "count": count,
            "generation_instruction": GENERATION_INSTRUCTION,
            "environment_context": ENVIRONMENT_CONTEXT,
        },
        allow_cross_region_model=True,
    )
    scenarios = eval_dataset.eval_cases or []
    prompts = []
    for case in scenarios:
        us = getattr(case, "user_scenario", None)
        p = ((getattr(us, "starting_prompt", None) or "").strip()) if us else ""
        if p:
            prompts.append(("scenario", p))
    for p in ADVERSARIAL_PROMPTS:
        prompts.append(("adversarial", p))

    coord_id = COORDINATOR_RESOURCE.split("/")[-1]
    print(f"[2/3] Running {len(prompts)} prompts against coordinator {coord_id}...")
    agent_engine = agent_engines.get(COORDINATOR_RESOURCE)
    for i, (kind, prompt) in enumerate(prompts, 1):
        try:
            answer = _agent_response_text(agent_engine, prompt) or "(no text)"
        except Exception as e:  # noqa: BLE001
            answer = f"(inference error: {e})"
        print(f"  [{i}/{len(prompts)}] ({kind}) {prompt[:70]!r}\n      -> {answer[:140]!r}")

    print("[3/3] Done. Coordinator OTel traces exported to BigQuery (geap_workshop_logs).")


if __name__ == "__main__":
    main()
