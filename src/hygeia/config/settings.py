"""Central configuration — pydantic-settings, ``HYGEIA_`` environment prefix.

Nested keys use ``__`` as the delimiter, e.g. ``HYGEIA_LLM__PROVIDER=ollama``
or ``HYGEIA_PRIVACY__LOCAL_ONLY=true``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class LLMSettings(BaseModel):
    """Which model backend to use, per tier.

    ``provider``:
        * ``auto``      — Anthropic if credentials are visible, else none.
        * ``anthropic`` — force the Anthropic SDK.
        * ``ollama``    — local Ollama server over httpx (nothing leaves the box).
        * ``none``      — deterministic offline mode (NullClient).
    """

    provider: str = "auto"
    model: str = "claude-opus-4-8"
    """Default tier — the workhorse model."""
    fast_model: str = "claude-haiku-4-5"
    """Cheap/fast tier for routing, extraction, and short structured calls."""
    strong_model: str = "claude-opus-4-8"
    """Strong tier for briefings, review narratives, and coaching plans."""
    max_tokens: int = 4096
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.1:8b"
    temperature: float | None = None
    """Only forwarded to the Ollama backend; Anthropic 4.7+/Fable reject it."""


class PrivacySettings(BaseModel):
    """How much of the record is allowed to leave the machine.

    Health data is the most re-identifiable data a person owns, so the defaults
    are conservative: identifiers are stripped from every prompt, and the raw
    vault is never uploaded anywhere by any code path in this package.
    """

    redact_before_egress: bool = True
    """Strip names, DOBs, MRNs, emails, phones and addresses from prompts."""
    local_only: bool = False
    """Refuse hosted providers outright — Ollama and offline paths only."""
    allow_image_egress: bool = False
    """Permit sending photographs to a hosted model.

    Off by default and deliberately separate from :attr:`redact_before_egress`:
    a photo of a lab report carries the patient's name, MRN and date of birth
    in pixels, where no text redactor can reach them. Turning this on is a real
    decision, so it is made explicitly rather than inherited.
    """
    log_egress: bool = True
    """Record every outbound prompt's size and purpose in the journal."""


class ProfileSettings(BaseModel):
    """The minimum demographics needed to pick reference ranges and targets.

    Deliberately coarse. Reference ranges vary by age and sex; nothing here is
    an identifier, and none of it is required for the agent to run.
    """

    age: int | None = None
    sex: Literal["male", "female", "unspecified"] = "unspecified"
    height_cm: float | None = None
    weight_kg: float | None = None
    activity_level: Literal["sedentary", "light", "moderate", "active", "athlete"] = "moderate"
    conditions: list[str] = Field(default_factory=list)
    """Free-text context, e.g. ['type 2 diabetes', 'hypertension']."""
    allergies: list[str] = Field(default_factory=list)


class AnalysisSettings(BaseModel):
    baseline_days: int = 28
    """Rolling window that defines "normal for you"."""
    anomaly_z: float = 3.0
    """Robust (MAD) z-score at which a reading is flagged as unusual."""
    min_points_for_trend: int = 7
    """Below this many samples a trend is reported as 'insufficient data'."""


class ShoppingSettings(BaseModel):
    monthly_budget: float = 200.0
    currency: str = "USD"
    require_approval: bool = True
    """Hard gate. HYGEIA proposes a basket; a human approves it. Always."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="HYGEIA_",
        env_nested_delimiter="__",
        extra="ignore",
    )

    llm: LLMSettings = Field(default_factory=LLMSettings)
    privacy: PrivacySettings = Field(default_factory=PrivacySettings)
    profile: ProfileSettings = Field(default_factory=ProfileSettings)
    analysis: AnalysisSettings = Field(default_factory=AnalysisSettings)
    shopping: ShoppingSettings = Field(default_factory=ShoppingSettings)
    home_dir: Path = Field(default_factory=lambda: Path.home() / ".hygeia")
    anthropic_api_key: str = ""
    """Optional explicit key; falls back to ANTHROPIC_API_KEY."""

    def data_dir(self) -> Path:
        """Return ``~/.hygeia`` (or the override), creating it if needed."""
        import contextlib
        import os

        self.home_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        with contextlib.suppress(OSError):
            os.chmod(self.home_dir, 0o700)
        return self.home_dir

    def vault_path(self) -> Path:
        """Path to the SQLite health vault."""
        return self.data_dir() / "vault.db"

    def resolved_anthropic_key(self) -> str:
        return self.anthropic_api_key or os.environ.get("ANTHROPIC_API_KEY", "")


settings = Settings()
