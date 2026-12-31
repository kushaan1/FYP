"""Configuration, read from backend/.env.

API keys and passwords are intentionally left empty in .env.example.
All code is written as if they are filled in; when they are empty the
API still starts, /health reports what is missing, and each pipeline
stage fails with a clear, stage-labelled error instead of crashing.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")


@dataclass(frozen=True)
class Settings:
    app_env: str = os.getenv("APP_ENV", "dev")
    api_prefix: str = os.getenv("API_PREFIX", "/api/v1")

    # Neo4j (fyp_trial). Password left empty until filled in .env.
    neo4j_uri: str = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    neo4j_username: str = os.getenv("NEO4J_USERNAME", "neo4j")
    neo4j_password: str = os.getenv("NEO4J_PASSWORD", "")
    neo4j_database: str = os.getenv("NEO4J_DATABASE", "neo4j")
    neo4j_timeout_seconds: float = float(os.getenv("NEO4J_TIMEOUT_SECONDS", "15"))

    # LLM. API key left empty until filled in .env.
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    model_name: str = os.getenv("MODEL_NAME", "gpt-4o-mini")
    llm_timeout_seconds: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "45"))

    # Actual Text2Cypher model, local via Ollama. No API key.
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    text2cypher_model: str = os.getenv(
        "TEXT2CYPHER_MODEL", "ed-neo4j/t2c-gemma3-4b-it-q8_0-35k"
    )
    text2cypher_timeout_seconds: float = float(
        os.getenv("TEXT2CYPHER_TIMEOUT_SECONDS", "120")
    )

    default_limit: int = int(os.getenv("DEFAULT_LIMIT", "25"))
    max_limit: int = int(os.getenv("MAX_LIMIT", "200"))

    @property
    def neo4j_configured(self) -> bool:
        return bool(self.neo4j_password)

    @property
    def llm_configured(self) -> bool:
        return bool(self.openai_api_key)

    def missing_configuration(self) -> list[str]:
        # OPENAI_API_KEY is optional: local Text2Cypher needs no key.
        # Only the Neo4j password blocks execution.
        missing: list[str] = []
        if not self.neo4j_configured:
            missing.append("NEO4J_PASSWORD is empty in backend/.env")
        return missing


settings = Settings()
