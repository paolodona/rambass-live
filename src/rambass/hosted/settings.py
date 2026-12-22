"""Settings: `LIVE_*` environment variables (docs/hosted.md)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LIVE_", env_file=".env", extra="ignore")

    env: Literal["development", "production"] = "development"
    data_dir: Path = Path("data")
    web_dir: Path | None = None  # the front end; default is the repo's web/
    repo_config_dir: Path | None = None  # copied to project/config at start; default the repo's
    public_url: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    allowed_emails: str = ""  # comma separated; empty lets NOBODY in
    admin_email: str = ""
    git_ref: str = "dev"
    host: str = "127.0.0.1"
    port: int = 8000
    max_chunk_mb: int = Field(default=50, ge=1, le=95)  # Cloudflare caps a request at 100 MB

    max_data_gb: int = Field(default=40, ge=1)  # the disk is shared with other sites

    @model_validator(mode="after")
    def _production_needs_public_url(self) -> Settings:
        if self.env == "production" and not self.public_url.startswith("https://"):
            raise ValueError("LIVE_PUBLIC_URL must be an https:// address when LIVE_ENV=production")
        return self

    @property
    def db_path(self) -> Path:
        return self.data_dir / "live.db"

    @property
    def allowlist(self) -> frozenset[str]:
        return frozenset(e.strip().lower() for e in self.allowed_emails.split(",") if e.strip())

    def is_allowed(self, email: str) -> bool:
        return email.strip().lower() in self.allowlist

    def is_admin(self, email: str) -> bool:
        """The admin has to be on the allowlist too: one list decides who gets in."""
        email = email.strip().lower()
        return bool(email) and email == self.admin_email.strip().lower() and self.is_allowed(email)

    @property
    def sign_in_ready(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)
