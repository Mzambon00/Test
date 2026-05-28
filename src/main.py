"""Entrypoint FastAPI — rotas, injeção de dependências e handlers de erro."""

from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, field_validator
from sqlalchemy.orm import Session

from src.application.use_cases.criar_cliente_use_case import (
    CriarClienteInput,
    CriarClienteUseCase,
    EmailDuplicadoError,
)
from src.application.use_cases.processar_webhook_use_case import (
    CardIdDivergentError,
    ClienteNaoEncontradoError,
    ProcessarWebhookInput,
    ProcessarWebhookUseCase,
)
from src.application.use_cases.reprocessar_pendentes_use_case import ReprocessarPendentesUseCase
from src.config import get_settings
from src.domain.entities.cliente import ClienteJaProcessadoError
from src.infrastructure.database.connection import create_tables, get_db
from src.infrastructure.database.repositories_impl import (
    SQLAlchemyClienteRepository,
    SQLAlchemyEventoRepository,
)
from src.infrastructure.graphql.pipefy_adapter import PipefyAdapter
from src.security import verificar_assinatura_webhook

# ── Logging ──────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    cfg = get_settings()

    # P0: Validar configuração obrigatória em produção
    if cfg.env != "dev":
        if not cfg.pipefy_token:
            raise RuntimeError(
                "PIPEFY_TOKEN é obrigatório em ambientes não-dev. "
                "Configure a variável de ambiente antes de iniciar."
            )
        if not cfg.webhook_secret:
            logger.warning(
                "WEBHOOK_SECRET não configurado em ambiente '%s' — "
                "o webhook não estará protegido por HMAC.", cfg.env
            )

    if cfg.auto_create_tables:
        create_tables()
        logger.info("Tabelas criadas/verificadas (AUTO_CREATE_TABLES=true).")
    else:
        logger.info("AUTO_CREATE_TABLES=false — use Alembic para migrations.")

    logger.info("Mundo Invest API v%s iniciada [env=%s]", cfg.app_version, cfg.env)
    yield


# ── App ───────────────────────────────────────────────────────────────────────

app = FastAPI(
    title="Mundo Invest API",
    version=get_settings().app_version,
    description="API de gestão de clientes com integração ao Pipefy.",
    lifespan=lifespan,
)


# ── Middleware: correlation ID ────────────────────────────────────────────────

@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
    request_id = request.headers.get("X-Request-ID", str(uuid.uuid4()))
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


# ── Schemas ───────────────────────────────────────────────────────────────────

class CriarClienteRequest(BaseModel):
    cliente_nome: str
    cliente_email: EmailStr
    tipo_solicitacao: str
    valor_patrimonio: float

    @field_validator("valor_patrimonio")
    @classmethod
    def patrimonio_nao_negativo(cls, v: float) -> float:
        if v < 0:
            raise ValueError("Patrimônio não pode ser negativo.")
        return v

    @field_validator("cliente_nome", "tipo_solicitacao")
    @classmethod
    def nao_vazio(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Campo não pode ser vazio.")
        return v


class WebhookPipefyRequest(BaseModel):
    event_id: str
    card_id: str
    cliente_email: EmailStr


# ── Factories de dependência ──────────────────────────────────────────────────

def _pipefy() -> PipefyAdapter:
    return PipefyAdapter()


def _criar_use_case(
    db: Session = Depends(get_db),
    pipefy: PipefyAdapter = Depends(_pipefy),
) -> CriarClienteUseCase:
    return CriarClienteUseCase(SQLAlchemyClienteRepository(db), pipefy)


def _webhook_use_case(
    db: Session = Depends(get_db),
    pipefy: PipefyAdapter = Depends(_pipefy),
) -> ProcessarWebhookUseCase:
    return ProcessarWebhookUseCase(
        SQLAlchemyClienteRepository(db),
        SQLAlchemyEventoRepository(db),
        pipefy,
    )


def _reprocessar_use_case(
    db: Session = Depends(get_db),
    pipefy: PipefyAdapter = Depends(_pipefy),
) -> ReprocessarPendentesUseCase:
    return ReprocessarPendentesUseCase(SQLAlchemyClienteRepository(db), pipefy)


# ── Rotas ─────────────────────────────────────────────────────────────────────

@app.post("/clientes", status_code=status.HTTP_201_CREATED)
def criar_cliente(
    body: CriarClienteRequest,
    use_case: CriarClienteUseCase = Depends(_criar_use_case),
) -> dict:  # type: ignore[type-arg]
    try:
        output = use_case.executar(CriarClienteInput(
            cliente_nome=body.cliente_nome,
            cliente_email=body.cliente_email,
            tipo_solicitacao=body.tipo_solicitacao,
            valor_patrimonio=body.valor_patrimonio,
        ))
    except EmailDuplicadoError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "id": output.id,
        "nome": output.nome,
        "email": output.email,
        "status": output.status,
        "prioridade": output.prioridade,
        "card_id": output.card_id,
        "integracao_pipefy": output.integracao_pipefy,
    }


@app.post(
    "/webhooks/pipefy/card-updated",
    dependencies=[Depends(verificar_assinatura_webhook)],  # P0: HMAC aqui
)
def webhook_pipefy(
    body: WebhookPipefyRequest,
    use_case: ProcessarWebhookUseCase = Depends(_webhook_use_case),
) -> dict:  # type: ignore[type-arg]
    try:
        output = use_case.executar(ProcessarWebhookInput(
            event_id=body.event_id,
            card_id=body.card_id,
            cliente_email=body.cliente_email,
        ))
    except ClienteNaoEncontradoError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except CardIdDivergentError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ClienteJaProcessadoError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return {
        "status": output.status,
        "event_id": output.event_id,
        "card_id": output.card_id,
        "pipefy_sync": output.pipefy_sync,
        **(
            {"prioridade": output.prioridade, "cliente_nome": output.cliente_nome}
            if output.status == "processed"
            else {}
        ),
    }


@app.post("/admin/reprocessar-pendentes", status_code=status.HTTP_200_OK)
def reprocessar_pendentes(
    use_case: ReprocessarPendentesUseCase = Depends(_reprocessar_use_case),
) -> dict:  # type: ignore[type-arg]
    """Reprocessa clientes com integração Pipefy pendente (integration_pending)."""
    output = use_case.executar()
    return {
        "total_encontrados": output.total_encontrados,
        "total_sucesso": output.total_sucesso,
        "total_falha": output.total_falha,
        "detalhes": output.detalhes,
    }


@app.get("/health")
def health() -> dict:  # type: ignore[type-arg]
    return {"status": "ok", "version": get_settings().app_version}


# ── Handler global ────────────────────────────────────────────────────────────

@app.exception_handler(Exception)
async def generic_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("Erro inesperado em %s", request.url)
    # Resposta genérica — detalhes internos ficam só no log
    return JSONResponse(status_code=500, content={"detail": "Erro interno do servidor."})
