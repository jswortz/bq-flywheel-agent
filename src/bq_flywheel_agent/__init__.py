"""BQ Flywheel Agent
=================
Agent deployed on Gemini Enterprise Agent Platform (GEAP) Agent Runtime.
Analyzes historic BigQuery OpenTelemetry (OTel) traces from coordinator agents (e.g. geap-tour),
runs rubric evaluation, and categorizes failure clusters.
"""

from bq_flywheel_agent.clustering import GEAPFailureClusterAnalyzer
from bq_flywheel_agent.config import Settings, settings
from bq_flywheel_agent.evaluator import RubricEvaluator
from bq_flywheel_agent.ingester import BQTraceIngester, PIIRedactor
from bq_flywheel_agent.parser import TrajectoryParser
from bq_flywheel_agent.reporter import FlywheelReporter

__version__ = "0.1.0"

__all__ = [
    "Settings",
    "settings",
    "BQTraceIngester",
    "PIIRedactor",
    "TrajectoryParser",
    "RubricEvaluator",
    "GEAPFailureClusterAnalyzer",
    "FlywheelReporter",
]
