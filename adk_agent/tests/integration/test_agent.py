# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types

from app.agent import root_agent


def test_agent_stream() -> None:
    """
    Integration test for the agent stream functionality.
    Tests that the agent returns valid streaming responses.
    """

    session_service = InMemorySessionService()

    session = session_service.create_session_sync(user_id="test_user", app_name="test")
    runner = Runner(agent=root_agent, session_service=session_service, app_name="test")

    # Drive the headline demo turn end-to-end through the Runner (exercises the
    # analyze_failure_clusters tool + text rendering), asserting a non-empty text answer.
    message = types.Content(
        role="user", parts=[types.Part.from_text(text="show the report")]
    )

    events = list(
        runner.run(
            new_message=message,
            user_id="test_user",
            session_id=session.id,
            run_config=RunConfig(streaming_mode=StreamingMode.SSE),
        )
    )
    assert len(events) > 0, "Expected at least one message"

    text = ""
    called_analyze = False
    for event in events:
        if not (event.content and event.content.parts):
            continue
        for part in event.content.parts:
            if part.text:
                text += part.text
            if getattr(part, "function_call", None) and (
                part.function_call.name == "analyze_failure_clusters"
            ):
                called_analyze = True
    assert text.strip(), "Expected a non-empty text answer for 'show the report'"
    assert called_analyze, "Expected the agent to call analyze_failure_clusters"
