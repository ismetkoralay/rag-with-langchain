"""Settings read from the environment and `.env`, so no other module has to."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: SecretStr = SecretStr("api-key")

    vector_store_url: str = "http://localhost:6333"
    vector_store_api_key: SecretStr = SecretStr("api-key")

    embedding_model: str = "nomic-embed-text:v1.5"
