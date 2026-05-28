"""Router de clientes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from src.api.schemas import CriarClienteRequest
from src.application.use_cases.criar_cliente_use_case import (
    CriarClienteInput,
    CriarClienteUseCase,
    EmailDuplicadoError,
)
from src.application.use_cases.reprocessar_pipefy_use_case import ReprocessarPipefyUseCase
from src.infrastructure.database.connection import get_db
from src.infrastructure.database.repositories_impl import SQLAlchemyClienteRepository
from src.infrastructure.graphql.pipefy_adapter import PipefyAdapter

router = APIRouter(prefix="/clientes", tags=["clientes"])


def _pipefy() -> PipefyAdapter:
    return PipefyAdapter()


def _criar_use_case(
    db: Session = Depends(get_db),
    pipefy: PipefyAdapter = Depends(_pipefy),
) -> CriarClienteUseCase:
    return CriarClienteUseCase(
        cliente_repo=SQLAlchemyClienteRepository(db),
        pipefy_service=pipefy,
    )


def _reprocessar_use_case(
    db: Session = Depends(get_db),
    pipefy: PipefyAdapter = Depends(_pipefy),
) -> ReprocessarPipefyUseCase:
    return ReprocessarPipefyUseCase(
        cliente_repo=SQLAlchemyClienteRepository(db),
        pipefy_service=pipefy,
    )


@router.post("", status_code=status.HTTP_201_CREATED)
def criar_cliente(
    body: CriarClienteRequest,
    use_case: CriarClienteUseCase = Depends(_criar_use_case),
) -> dict:  # type: ignore[type-arg]
    try:
        output = use_case.executar(
            CriarClienteInput(
                cliente_nome=body.cliente_nome,
                cliente_email=body.cliente_email,
                tipo_solicitacao=body.tipo_solicitacao,
                valor_patrimonio=body.valor_patrimonio,
            )
        )
    except EmailDuplicadoError as exc:
        raise HTTPException(422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, detail=str(exc)) from exc

    return {
        "id": output.id,
        "nome": output.nome,
        "email": output.email,
        "status": output.status,
        "prioridade": output.prioridade,
        "card_id": output.card_id,
        "integracao_pipefy": output.integracao_pipefy,
    }


@router.post("/reprocessar-pipefy", status_code=status.HTTP_200_OK)
def reprocessar_pipefy(
    use_case: ReprocessarPipefyUseCase = Depends(_reprocessar_use_case),
) -> dict:  # type: ignore[type-arg]
    """Reprocessa todos os clientes com integracao_pipefy='integration_pending'."""
    output = use_case.executar()
    return {
        "total": output.total,
        "sucesso": output.sucesso,
        "falhou": output.falhou,
        "detalhes": output.detalhes,
    }
