"""Configuration module for BQ Flywheel Agent."""

import os
from dataclasses import dataclass, field


@dataclass
class Settings:
    """Application settings loaded from environment variables or defaults."""

    geap_instance_id: str = field(
        default_factory=lambda: os.getenv("GEAP_INSTANCE_ID", "gemini-enterprise-1763490144996")
    )
    gcp_project_id: str = field(
        default_factory=lambda: os.getenv(
            "GCP_PROJECT_ID", os.getenv("GOOGLE_CLOUD_PROJECT", "demo-gcp-project")
        )
    )
    gcp_region: str = field(default_factory=lambda: os.getenv("GCP_REGION", "us-central1"))
    bq_telemetry_dataset: str = field(
        default_factory=lambda: os.getenv("BQ_TELEMETRY_DATASET", "geap_telemetry")
    )
    bq_telemetry_table: str = field(
        default_factory=lambda: os.getenv("BQ_TELEMETRY_TABLE", "otel_spans_v1")
    )
    eval_judge_model: str = field(
        default_factory=lambda: os.getenv("EVAL_JUDGE_MODEL", "gemini-2.5-pro")
    )
    eval_sampling_rate: float = field(
        default_factory=lambda: float(os.getenv("EVAL_SAMPLING_RATE", "1.0"))
    )
    failure_cluster_threshold: float = field(
        default_factory=lambda: float(os.getenv("FAILURE_CLUSTER_THRESHOLD", "0.70"))
    )
    target_agent_name: str = field(
        default_factory=lambda: os.getenv("TARGET_AGENT_NAME", "geap-tour-coordinator")
    )
    target_sla_ms: float = field(
        default_factory=lambda: float(os.getenv("TARGET_SLA_MS", "5000.0"))
    )

    @property
    def full_table_id(self) -> str:
        """Returns fully qualified BigQuery table name."""
        return f"{self.gcp_project_id}.{self.bq_telemetry_dataset}.{self.bq_telemetry_table}"


settings = Settings()
