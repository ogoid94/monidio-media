import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import field_validator, model_validator
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Customise settings sources to allow comma-separated string lists from env."""
        def _safe_decode_complex_value(field_name: str, field: Any, value: Any) -> Any:
            try:
                return json.loads(value)
            except Exception:
                return value

        if hasattr(env_settings, "decode_complex_value"):
            env_settings.decode_complex_value = (  # type: ignore[method-assign]
                _safe_decode_complex_value
            )
        if hasattr(dotenv_settings, "decode_complex_value"):
            dotenv_settings.decode_complex_value = (  # type: ignore[method-assign]
                _safe_decode_complex_value
            )

        return (init_settings, env_settings, dotenv_settings, file_secret_settings)

    # Environment
    env: Literal["development", "production", "test"] = "development"

    # Database
    database_url: str = (
        "postgresql+asyncpg://postgres:postgres@localhost:5432/mediatracker"
    )
    db_pool_size: int = 10
    db_max_overflow: int = 5
    db_pool_timeout: float = 30.0
    db_pool_recycle: int = 1800
    db_echo: bool = False

    # Cloudflare Access Authentication (M0.2)
    cf_access_team_domain: str = ""
    cf_access_aud: str = ""
    dev_auth_email: str | None = None

    # Admin derivation
    admin_emails: list[str] = []

    # External APIs (M1, M2)
    tmdb_api_key: str = ""
    mdblist_api_key: str = ""
    igdb_client_id: str = ""  # Video games (free Twitch developer app)
    igdb_client_secret: str = ""
    openlibrary_contact: str = ""  # Email or URL sent to Open Library; allows 3 requests/s
    kaggle_username: str = ""  # Optional; AniList dataset is public (zero credentials needed)
    kaggle_key: str = ""  # Optional; AniList dataset is public (zero credentials needed)
    imdb_min_votes: int = 100
    imdb_wr_m: int = 1000
    anibridge_mappings_url: str = (
        "https://github.com/anibridge/anibridge-mappings/releases/latest/download/mappings.json"
    )

    # Storage paths
    uploads_dir: Path = Path("uploads")
    downloads_dir: Path = Path("downloads")

    @field_validator("database_url", mode="before")
    @classmethod
    def normalize_database_url(cls, v: Any) -> str:
        """Ensure the database URL uses the asyncpg driver and lowercase scheme."""
        if not isinstance(v, str):
            return str(v)
        url = v.strip()
        if "://" in url:
            scheme, _sep, rest = url.partition("://")
            scheme_lower = scheme.lower()
            if scheme_lower in ("postgres", "postgresql"):
                return f"postgresql+asyncpg://{rest}"
            return f"{scheme_lower}://{rest}"
        return url

    @field_validator("admin_emails", mode="before")
    @classmethod
    def parse_admin_emails(cls, v: Any) -> list[str]:
        """Parse comma-separated strings or lists into lowercased email addresses."""
        if isinstance(v, str):
            return [email.strip().lower() for email in v.split(",") if email.strip()]
        if isinstance(v, (list, tuple, set)):
            return [str(email).strip().lower() for email in v if str(email).strip()]
        return []

    @model_validator(mode="after")
    def validate_production_guards(self) -> "Settings":
        """Strictly prohibit DEV_AUTH_EMAIL bypass when ENV=production."""
        if self.env == "production" and self.dev_auth_email:
            raise ValueError(
                "DEV_AUTH_EMAIL dev bypass is strictly forbidden when ENV=production."
            )
        return self

    def is_admin(self, email: str | None) -> bool:
        """Derive admin status strictly from ADMIN_EMAILS environment variable."""
        if not email:
            return False
        return email.strip().lower() in self.admin_emails

    @property
    def cf_access_team_url(self) -> str:
        """Return the base Cloudflare Access team URL, or empty string if unconfigured."""
        domain = (
            self.cf_access_team_domain.strip()
            .removeprefix("https://")
            .removeprefix("http://")
            .removesuffix(".cloudflareaccess.com")
            .strip("/")
        )
        if not domain:
            return ""
        return f"https://{domain}.cloudflareaccess.com"

    @property
    def cf_access_certs_url(self) -> str:
        """Return Cloudflare Access certs endpoint, or empty string if unconfigured."""
        if not self.cf_access_team_url:
            return ""
        return f"{self.cf_access_team_url}/cdn-cgi/access/certs"

    @property
    def cf_access_logout_url(self) -> str:
        """Return the Cloudflare Access logout URL, or empty string if unconfigured."""
        if not self.cf_access_team_url:
            return ""
        return f"{self.cf_access_team_url}/cdn-cgi/access/logout"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings singleton."""
    return Settings()
