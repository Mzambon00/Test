"""Adaptador HTTP para a API GraphQL do Pipefy."""

from __future__ import annotations

import logging

import httpx

from src.config import get_settings
from src.domain.entities.cliente import Cliente
from src.domain.repositories.interfaces import PipefyService

logger = logging.getLogger(__name__)

_PIPEFY_URL = "https://api.pipefy.com/graphql"

_CRIAR_CARD_MUTATION = """
mutation CriarCard($pipe_id: ID!, $title: String!, $fields: [FieldValueInput!]) {
  createCard(input: {pipe_id: $pipe_id, title: $title, fields_attributes: $fields}) {
    card { id }
  }
}
"""

# Mutation corrigida: atualiza os campos reais do card (status e prioridade),
# não apenas o título. Os field_id devem corresponder aos IDs reais do seu pipe.
_ATUALIZAR_CARD_MUTATION = """
mutation AtualizarCard($card_id: ID!, $fields: [FieldValueInput!]!) {
  updateCard(input: {id: $card_id, fields_attributes: $fields}) {
    card {
      id
      title
    }
  }
}
"""


class PipefyAdapter(PipefyService):
    def __init__(self) -> None:
        cfg = get_settings()
        self._headers = {
            "Authorization": f"Bearer {cfg.pipefy_token}",
            "Content-Type": "application/json",
        }
        self._pipe_id = cfg.pipefy_pipe_id

    def criar_card(self, cliente: Cliente) -> str:
        payload = {
            "query": _CRIAR_CARD_MUTATION,
            "variables": {
                "pipe_id": self._pipe_id,
                "title": cliente.nome,
                "fields": [
                    {"field_id": "email", "field_value": str(cliente.email)},
                    {"field_id": "prioridade", "field_value": cliente.prioridade.value},
                    {"field_id": "tipo_solicitacao", "field_value": cliente.tipo_solicitacao},
                ],
            },
        }
        response = self._post(payload)
        card_id: str = response["data"]["createCard"]["card"]["id"]
        logger.info("Card criado no Pipefy: %s", card_id)
        return card_id

    def atualizar_card(self, card_id: str, status: str, prioridade: str) -> None:
        """Atualiza campos reais do card — status e prioridade — não apenas o título."""
        payload = {
            "query": _ATUALIZAR_CARD_MUTATION,
            "variables": {
                "card_id": card_id,
                "fields": [
                    {"field_id": "status_cliente", "field_value": status},
                    {"field_id": "prioridade", "field_value": prioridade},
                ],
            },
        }
        self._post(payload)
        logger.info("Card %s atualizado no Pipefy (status=%s, prioridade=%s).", card_id, status, prioridade)

    def _post(self, payload: dict) -> dict:  # type: ignore[type-arg]
        with httpx.Client(timeout=10) as client:
            resp = client.post(_PIPEFY_URL, json=payload, headers=self._headers)
        resp.raise_for_status()
        data: dict = resp.json()  # type: ignore[type-arg]
        if "errors" in data:
            raise RuntimeError(f"Erro GraphQL Pipefy: {data['errors']}")
        return data
