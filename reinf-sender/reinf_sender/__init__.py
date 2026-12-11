"""Envio de eventos da EFD-Reinf à Receita Federal: assinatura, lotes, transmissão e recibos.

Fluxo: ``CertificadoA1`` → ``assinar_evento`` → ``esquemas.validar`` →
``dividir_em_lotes`` → ``ReinfCliente.enviar_lote`` → ``ReinfCliente.consultar_lote``.
A linha de comando (``python -m reinf_sender``) junta tudo com o registro SQLite.
"""

__version__ = "1.1.2"

from .assinatura import AssinaturaError, assinar_evento, id_do_evento
from .certificado import CertificadoA1, CertificadoInvalidoError
from .cliente import (
    ReinfCertificadoRecusado,
    ReinfCliente,
    ReinfErroComunicacao,
    ReinfTenteMaisTarde,
    RespostaHttp,
)
from .esquemas import EsquemaNaoEncontradoError, XmlInvalidoError, validar
from .identificadores import gerar_id_evento, id_valido
from .lote import MAX_EVENTOS_POR_LOTE, LoteError, LoteMontado, dividir_em_lotes, montar_lote
from .retorno import Ocorrencia, RetornoEvento, RetornoLote, ler_retorno_lote

__all__ = [
    "MAX_EVENTOS_POR_LOTE",
    "AssinaturaError",
    "CertificadoA1",
    "CertificadoInvalidoError",
    "EsquemaNaoEncontradoError",
    "LoteError",
    "LoteMontado",
    "Ocorrencia",
    "ReinfCertificadoRecusado",
    "ReinfCliente",
    "ReinfErroComunicacao",
    "ReinfTenteMaisTarde",
    "RespostaHttp",
    "RetornoEvento",
    "RetornoLote",
    "XmlInvalidoError",
    "__version__",
    "assinar_evento",
    "dividir_em_lotes",
    "gerar_id_evento",
    "id_do_evento",
    "id_valido",
    "ler_retorno_lote",
    "montar_lote",
    "validar",
]
