"""Configurações da aplicação via variáveis de ambiente."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

APP_VERSION = "2.2.0"  # fonte única de verdade para versão


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    database_url: str = "sqlite:///./mundo_invest.db"
    pipefy_token: str = ""
    pipefy_pipe_id: str = "302428309"
    db_echo: bool = False
    app_version: str = APP_VERSION

    # "dev" ignora validações obrigatórias; qualquer outro valor é tratado como produção
    env: str = "dev"

    # Secret para validar assinatura HMAC dos webhooks do Pipefy
    # Deve ser configurado em produção; vazio = sem validação (apenas dev)
    webhook_secret: str = ""

    # True apenas para demo/dev — em produção use Alembic
    auto_create_tables: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
