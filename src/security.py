"""Segurança: validação de assinatura HMAC para webhooks do Pipefy."""

from __future__ import annotations

import hashlib
import hmac
import logging

from fastapi import Header, HTTPException, Request

from src.config import get_settings

logger = logging.getLogger(__name__)


async def verificar_assinatura_webhook(
    request: Request,
    x_pipefy_signature: str | None = Header(default=None),
) -> None:
    """Dependency FastAPI — valida assinatura HMAC do Pipefy.

    O Pipefy envia o header X-Pipefy-Signature: sha256=<hex>
    onde o hex é HMAC-SHA256 do body usando o WEBHOOK_SECRET.

    Em ambiente dev (webhook_secret vazio) a validação é ignorada.
    Em produção, chamadas sem assinatura válida retornam 401.
    """
    secret = get_settings().webhook_secret

    if not secret:
        logger.warning(
            "WEBHOOK_SECRET não configurado — validação de assinatura ignorada (apenas dev)."
        )
        return

    if not x_pipefy_signature:
        raise HTTPException(
            status_code=401,
            detail="Header X-Pipefy-Signature ausente.",
        )

    body = await request.body()
    assinatura_esperada = "sha256=" + hmac.new(
        secret.encode(), body, hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(assinatura_esperada, x_pipefy_signature):
        logger.warning("Assinatura HMAC inválida recebida no webhook.")
        raise HTTPException(
            status_code=401,
            detail="Assinatura do webhook inválida.",
        )
