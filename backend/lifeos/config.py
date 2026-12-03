"""Environment-based configuration.

All values come from process environment variables (optionally populated from a
local, git-ignored `.env` file). No secrets are stored in the repository.
"""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from lifeos.google_scopes import GOOGLE_OAUTH_SCOPES


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LIFEOS_", env_file=".env", extra="ignore"
    )

    environment: str = "development"
    database_url: str = "postgresql://localhost:5432/lifeos"
    frontend_origin: str = "http://localhost:3000"
    demo_mode_default: bool = False

    llm_api_key: SecretStr | None = None
    web_search_api_key: SecretStr | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    token_encryption_key: SecretStr | None = None

    @property
    def google_oauth_scopes(self) -> tuple[str, ...]:
        """Scopes requested during Google OAuth consent (fixed minimum set, Req 13.6)."""
        return GOOGLE_OAUTH_SCOPES

    @property
    def use_postgres(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
