from __future__ import annotations

import hashlib
import os
from pathlib import Path

from pydantic import BaseModel, Field, model_validator


class Neo4jSettings(BaseModel):
    uri: str = "bolt://localhost:7687"
    username: str = "neo4j"
    password: str = "neo4j"
    database: str = "neo4j"
    timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls, **overrides: object) -> "Neo4jSettings":
        data = {
            "uri": os.getenv("TEXT2CYPHER_NEO4J_URI", cls.model_fields["uri"].default),
            "username": os.getenv("TEXT2CYPHER_NEO4J_USERNAME", cls.model_fields["username"].default),
            "password": os.getenv("TEXT2CYPHER_NEO4J_PASSWORD", cls.model_fields["password"].default),
            "database": os.getenv("TEXT2CYPHER_NEO4J_DATABASE", cls.model_fields["database"].default),
            "timeout_seconds": float(
                os.getenv(
                    "TEXT2CYPHER_NEO4J_TIMEOUT_SECONDS",
                    cls.model_fields["timeout_seconds"].default,
                )
            ),
        }
        data.update({key: value for key, value in overrides.items() if value is not None})
        return cls(**data)


class OpenAICompatibleLLMSettings(BaseModel):
    model: str = "gpt-4o-mini"
    api_key: str = "EMPTY"
    base_url: str | None = None
    temperature: float = 0.0
    max_tokens: int | None = None
    timeout_seconds: float = 18.0
    max_retries: int = 0
    thinking_enabled: bool = False

    @classmethod
    def from_env(cls, **overrides: object) -> "OpenAICompatibleLLMSettings":
        max_tokens_raw = os.getenv("TEXT2CYPHER_OPENAI_MAX_TOKENS")
        data = {
            "model": os.getenv("TEXT2CYPHER_OPENAI_MODEL", cls.model_fields["model"].default),
            "api_key": os.getenv("TEXT2CYPHER_OPENAI_API_KEY", cls.model_fields["api_key"].default),
            "base_url": os.getenv("TEXT2CYPHER_OPENAI_BASE_URL"),
            "temperature": float(
                os.getenv(
                    "TEXT2CYPHER_OPENAI_TEMPERATURE",
                    cls.model_fields["temperature"].default,
                )
            ),
            "max_tokens": int(max_tokens_raw) if max_tokens_raw else None,
            "timeout_seconds": float(
                os.getenv(
                    "TEXT2CYPHER_OPENAI_TIMEOUT_SECONDS",
                    cls.model_fields["timeout_seconds"].default,
                )
            ),
            "max_retries": int(
                os.getenv(
                    "TEXT2CYPHER_OPENAI_MAX_RETRIES",
                    cls.model_fields["max_retries"].default,
                )
            ),
            "thinking_enabled": os.getenv(
                "TEXT2CYPHER_OPENAI_THINKING_ENABLED",
                cls.model_fields["thinking_enabled"].default,
            ),
        }
        data.update({key: value for key, value in overrides.items() if value is not None})
        return cls(**data)


class Text2CypherProfileSettings(BaseModel):
    path: str | None = None
    content: str = ""
    digest: str | None = None

    @model_validator(mode="after")
    def populate_digest(self) -> "Text2CypherProfileSettings":
        if self.content and not self.digest:
            self.digest = hashlib.sha256(self.content.encode("utf-8")).hexdigest()
        return self

    @classmethod
    def from_env(cls) -> "Text2CypherProfileSettings":
        raw_path = os.getenv("TEXT2CYPHER_PROFILE_PATH")
        if not raw_path:
            return cls()

        profile_path = Path(raw_path).expanduser()
        content = profile_path.read_text(encoding="utf-8")
        return cls(path=raw_path, content=content)


class AppSettings(BaseModel):
    neo4j: Neo4jSettings = Field(default_factory=Neo4jSettings)
    llm: OpenAICompatibleLLMSettings = Field(default_factory=OpenAICompatibleLLMSettings)
    profile: Text2CypherProfileSettings = Field(default_factory=Text2CypherProfileSettings)
    answer_timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls) -> "AppSettings":
        return cls(
            neo4j=Neo4jSettings.from_env(),
            llm=OpenAICompatibleLLMSettings.from_env(),
            profile=Text2CypherProfileSettings.from_env(),
            answer_timeout_seconds=float(
                os.getenv(
                    "TEXT2CYPHER_ANSWER_TIMEOUT_SECONDS",
                    cls.model_fields["answer_timeout_seconds"].default,
                )
            ),
        )
