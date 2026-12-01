"""Runtime configuration, read from `backend/.env` or the process environment.

See `.env.example`; secrets are never hardcoded. `ANTHROPIC_API_KEY` maps to
`anthropic_api_key`.
"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Absolute path so `.env` loads no matter which directory the server is launched from.
_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"  # -> backend/.env


class Settings(BaseSettings):
    """The backend's settings: the API key, and the Claude model each role uses.

    Attributes:
        model_config: Read `backend/.env`, ignoring keys that aren't settings.
        anthropic_api_key: The Anthropic API key; empty when unset.
        rater_model: The canonical rater.
        second_rater_model: The cheaper rater, for convergence checks.
        renderer_model: The engine's rendering model.
    """
    model_config = SettingsConfigDict(env_file=str(_ENV_FILE), extra="ignore")

    # Claude models (see the Anthropic API docs for current IDs).
    anthropic_api_key: str = ""  # reads ANTHROPIC_API_KEY (env or backend/.env)
    rater_model: str = "claude-opus-4-8"       # canonical rater
    second_rater_model: str = "claude-haiku-4-5"  # cheap convergence rater
    renderer_model: str = "claude-opus-4-8"    # the engine's rendering layer (M4)


settings = Settings()
