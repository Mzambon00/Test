"""Fixtures compartilhadas entre todos os testes."""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.domain.entities.cliente import Cliente
from src.domain.repositories.interfaces import PipefyService
from src.infrastructure.database.connection import get_db
from src.infrastructure.database.models import Base
from src.main import app


@pytest.fixture(scope="function")
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine)


class FakePipefyService(PipefyService):
    def __init__(self) -> None:
        self.cards_criados: list[str] = []
        self.cards_atualizados: list[tuple[str, str, str]] = []
        self.deve_falhar: bool = False

    def criar_card(self, cliente: Cliente) -> str:
        if self.deve_falhar:
            raise RuntimeError("Pipefy indisponível (simulado)")
        card_id = f"card_{cliente.nome.lower().replace(' ', '_')}"
        self.cards_criados.append(card_id)
        return card_id

    def atualizar_card(self, card_id: str, status: str, prioridade: str) -> None:
        if self.deve_falhar:
            raise RuntimeError("Pipefy indisponível (simulado)")
        self.cards_atualizados.append((card_id, status, prioridade))


@pytest.fixture
def fake_pipefy() -> FakePipefyService:
    return FakePipefyService()


@pytest.fixture
def client(db_session: Session, fake_pipefy: FakePipefyService) -> Generator[TestClient, None, None]:
    import src.main as main_module
    from src.security import verificar_assinatura_webhook

    def override_get_db() -> Generator[Session, None, None]:
        yield db_session

    # Ignora HMAC nos testes (testado separadamente)
    async def skip_hmac() -> None:
        return None

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[main_module._pipefy] = lambda: fake_pipefy
    app.dependency_overrides[verificar_assinatura_webhook] = skip_hmac

    with TestClient(app) as c:
        yield c

    app.dependency_overrides.clear()
