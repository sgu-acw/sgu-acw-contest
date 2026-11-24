"""独立校赛监考服务端配置（全部使用 SGU_CONTEST_ 前缀环境变量）。"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="SGU_CONTEST_",
        env_file=".env",
        extra="ignore",
    )

    database_url: str = "sqlite:///./contest.db"
    storage_dir: str = "./storage"

    # 工作坊 OAuth 2.0 + PKCE 配置（仅认证对接，业务完全隔离）
    workshop_public_url: str = "https://sgu-acw.zh314.xyz"
    workshop_api_base: str = "http://127.0.0.1:8091"
    workshop_origin_secret: str = ""
    oauth_client_id: str = ""
    oauth_client_secret: str = ""
    oauth_redirect_uri: str = "http://127.0.0.1:5174/oauth/callback"
    client_oauth_client_id: str = ""

    # 本地应急/开发监考口令（生产应配置强口令或完全使用工作坊 OAuth 管理员登录）
    bootstrap_proctor_password: str = "dev-proctor-123456"
    # 仅测试/本地联调开启；生产默认关闭，强制经工作坊 OAuth 核验队长身份
    allow_dev_client_bind: bool = False

    session_ttl_hours: int = 12
    cors_origins: str = (
        "http://127.0.0.1:5174,http://localhost:5174,http://127.0.0.1:5173,http://localhost:5173"
    )

    @property
    def storage_path(self) -> Path:
        return Path(self.storage_dir).resolve()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
