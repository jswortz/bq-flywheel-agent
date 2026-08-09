"""Shared GEAP Automatic Loss Analysis taxonomy constants.

Single source of truth for failure-cluster titles, loss patterns, and the error
signatures used to classify degraded trajectories. Imported by both the failure
analyzer (classification) and the reporter (recommendation generation) so the two
never drift on a hand-copied string.

Aligned with the GEAP Evaluation & Failure Cluster specification
(``multi_turn_task_success_v1`` taxonomy):
https://docs.cloud.google.com/gemini-enterprise-agent-platform/optimize/evaluation/view-results
"""

TAXONOMY_ID = "multi_turn_task_success_v1"

# --- Cluster titles (stable keys shared with the reporter) -------------------
TITLE_RETRY_LOOP = "Infinite Reasoning Loop & Tool Retry"
TITLE_SCHEMA_VIOLATION = "Tool Parameter Schema Violation"
TITLE_HALLUCINATED_ARGS = "Hallucinated Tool Arguments"
TITLE_TOOL_ERROR = "Tool Execution Error"
TITLE_SLA_BREACH = "SLA Target Latency Exceeded"
TITLE_GROUNDING = "Reasoning Grounding & Goal Completion Violation"

# --- GEAP loss patterns ------------------------------------------------------
LOSS_TOOL_FAILURE = "Tool Failure"
LOSS_HALLUCINATION_OF_ACTION = "Hallucination of Action"
LOSS_SLA_EFFICIENCY = "SLA / Efficiency Violation"
LOSS_GROUNDING = "Grounding Violation"

# --- Error-signature keyword sets (lowercased matching) ----------------------
TIMEOUT_KEYWORDS = ("timeout", "504", "503", "gateway", "unavailable", "deadline")
SCHEMA_KEYWORDS = ("syntax", "unquoted", "column", "identifier", "schema")
HALLUCINATION_KEYWORDS = (
    "not a valid parameter",
    "invalidargument",
    "unknown parameter",
    "unknown field",
    "unexpected keyword",
    "hallucin",
)
