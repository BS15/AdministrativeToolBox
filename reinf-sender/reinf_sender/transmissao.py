"""Assinatura, envio e consulta de lotes da EFD-Reinf, com registro local em SQLite.

Ordem de cada transmissão:

1. confere ``tpAmb`` de cada evento contra o ambiente do cliente (evita mandar
   evento de teste para produção e vice-versa);
2. assina cada evento e valida contra o XSD oficial (já com a assinatura);
3. divide em lotes de até 50 e valida o envelope;
4. grava lotes e eventos antes de enviar: um ``id`` já registrado não é reenviado;
5. envia cada lote e grava protocolo ou recusa.

O processamento na Receita é assíncrono: ``consultar_lote`` busca o resultado
depois (comando ``consultar``).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from lxml import etree

from . import esquemas, registro
from .assinatura import assinar_evento, id_do_evento
from .cliente import ReinfCliente, ReinfErroComunicacao
from .lote import dividir_em_lotes
from .retorno import (
    LOTE_EM_PROCESSAMENTO,
    LOTE_PROCESSADO_COM_OCORRENCIAS,
    LOTE_PROCESSADO_SUCESSO,
    RetornoLote,
)

logger = logging.getLogger(__name__)

AMBIENTE_PRODUCAO = 1


class TransmissaoError(ValueError):
    """Eventos que não podem ser transmitidos como estão."""


@dataclass(frozen=True)
class EventoParaEnvio:
    """Evento ainda sem assinatura, com a referência de onde ele veio (arquivo, linha da planilha...)."""

    xml: bytes
    referencia_origem: str = ""


@dataclass(frozen=True)
class EventoPreparado:
    xml_assinado: bytes
    id_evento: str
    tipo: str
    referencia_origem: str


def _parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True)


def _tp_amb_do_evento(raiz: etree._Element) -> str:
    for item in raiz.iter():
        if isinstance(item.tag, str) and etree.QName(item).localname == "tpAmb":
            return (item.text or "").strip()
    return ""


def preparar(evento: EventoParaEnvio, cliente: ReinfCliente) -> EventoPreparado:
    """Confere o ambiente, assina e valida no XSD. Não envia nada."""
    origem = evento.referencia_origem or "sem referência"
    try:
        raiz = etree.fromstring(evento.xml, _parser())
    except etree.XMLSyntaxError as exc:
        raise TransmissaoError(f"{origem}: XML malformado ({exc}).") from exc
    tp_amb = _tp_amb_do_evento(raiz)
    if tp_amb != str(cliente.ambiente):
        raise TransmissaoError(
            f"{origem}: evento com tpAmb={tp_amb or '?'} não pode ir ao ambiente {cliente.ambiente}."
        )
    assinado = assinar_evento(evento.xml, cliente.certificado)
    try:
        raiz_assinada = esquemas.validar(assinado)
    except esquemas.XmlInvalidoError as exc:
        raise TransmissaoError(f"{origem}: {exc}") from exc
    except esquemas.EsquemaNaoEncontradoError as exc:
        raise TransmissaoError(f"{origem}: {exc} (leiaute desatualizado?)") from exc
    tipo = esquemas.tipo_do_namespace(etree.QName(raiz_assinada).namespace or "")
    return EventoPreparado(assinado, id_do_evento(assinado), tipo, evento.referencia_origem)


def transmitir_eventos(
    eventos: Sequence[EventoParaEnvio],
    *,
    cliente: ReinfCliente,
    reg: registro.Registro,
    tp_insc: str,
    nr_insc: str,
    confirmar_producao: bool = False,
    tamanho_lote: int = 50,
) -> list[int]:
    """Assina, valida, empacota, grava e envia os eventos; devolve os ids dos lotes no registro."""
    if cliente.ambiente == AMBIENTE_PRODUCAO and not confirmar_producao:
        raise TransmissaoError("Envio para PRODUÇÃO exige confirmação explícita.")
    if not eventos:
        raise TransmissaoError("Nenhum evento para transmitir.")

    preparados = [preparar(evento, cliente) for evento in eventos]
    repetidos = reg.ids_ja_registrados([p.id_evento for p in preparados])
    if repetidos:
        raise TransmissaoError(f"Eventos já enviados antes (não serão reenviados): {', '.join(repetidos)}")
    por_id = {p.id_evento: p for p in preparados}
    lotes_montados = dividir_em_lotes(tp_insc, nr_insc, [p.xml_assinado for p in preparados], tamanho_lote)

    ids_lotes = []
    for montado in lotes_montados:
        ids_lotes.append(
            reg.criar_lote(
                ambiente=cliente.ambiente,
                tp_insc=str(tp_insc),
                nr_insc=nr_insc,
                xml_enviado=montado.xml.decode("utf-8"),
                eventos=[
                    {
                        "id_evento": id_evento,
                        "tipo": por_id[id_evento].tipo,
                        "xml_assinado": por_id[id_evento].xml_assinado.decode("utf-8"),
                        "referencia_origem": por_id[id_evento].referencia_origem,
                    }
                    for id_evento in montado.ids_eventos
                ],
            )
        )
    for lote_id in ids_lotes:
        _enviar(lote_id, cliente, reg)
    return ids_lotes


def _enviar(lote_id: int, cliente: ReinfCliente, reg: registro.Registro) -> None:
    lote = reg.lote(lote_id)
    logger.info("Enviando lote %s ao ambiente %s", lote_id, lote["ambiente"])
    try:
        resposta = cliente.enviar_lote(lote["xml_enviado"].encode("utf-8"))
    except ReinfErroComunicacao as exc:
        reg.atualizar_lote(
            lote_id,
            status=registro.FALHA_COMUNICACAO,
            desc_resposta=str(exc),
            resposta_envio=(exc.corpo or b"").decode("utf-8", errors="replace"),
        )
        return

    campos = {
        "enviado_em": registro.agora(),
        "resposta_envio": resposta.corpo.decode("utf-8", errors="replace"),
        "status": registro.RECUSADO,
    }
    retorno = resposta.retorno
    if resposta.status_http == 201 and retorno and retorno.protocolo:
        campos.update(status=registro.EM_PROCESSAMENTO, protocolo=retorno.protocolo)
    if retorno:
        campos.update(
            cd_resposta=retorno.cd_resposta,
            desc_resposta=retorno.descricao,
            ocorrencias=[o.como_dict() for o in retorno.ocorrencias],
        )
    reg.atualizar_lote(lote_id, **campos)


def _aplicar_consulta(lote_id: int, retorno: RetornoLote, reg: registro.Registro) -> dict:
    campos = {
        "cd_resposta": retorno.cd_resposta,
        "desc_resposta": retorno.descricao,
        "ocorrencias": [o.como_dict() for o in retorno.ocorrencias],
    }
    if retorno.cd_resposta == LOTE_PROCESSADO_SUCESSO:
        campos["status"] = registro.PROCESSADO
    elif retorno.cd_resposta == LOTE_PROCESSADO_COM_OCORRENCIAS:
        campos["status"] = registro.PROCESSADO_COM_OCORRENCIAS
    elif retorno.cd_resposta != LOTE_EM_PROCESSAMENTO:
        logger.warning("Consulta do lote %s devolveu cdResposta=%s", lote_id, retorno.cd_resposta)

    for item in retorno.eventos:
        achou = reg.atualizar_evento(
            lote_id,
            item.id_evento,
            cd_retorno=item.cd_retorno,
            desc_retorno=item.descricao,
            recibo=item.recibo or "",
            hash=item.hash or "",
            duplicado=int(item.duplicado),
            ocorrencias=[o.como_dict() for o in item.ocorrencias],
            xml_retorno=item.xml.decode("utf-8", errors="replace"),
            status=registro.ACEITO if item.aceito else registro.REJEITADO,
        )
        if not achou:
            logger.warning("Retorno para evento desconhecido %s no lote %s", item.id_evento, lote_id)
    return campos


def consultar_lote(lote_id: int, cliente: ReinfCliente, reg: registro.Registro) -> None:
    """Consulta um lote em processamento e grava o resultado de cada evento."""
    lote = reg.lote(lote_id)
    if lote is None:
        raise TransmissaoError(f"Lote {lote_id} não existe no registro.")
    if not lote["protocolo"]:
        raise TransmissaoError("Lote sem protocolo: não foi recebido pela Receita.")
    if int(lote["ambiente"]) != cliente.ambiente:
        raise TransmissaoError("O cliente aponta para outro ambiente que o do lote.")
    resposta = cliente.consultar_lote(lote["protocolo"])
    campos = {
        "consultado_em": registro.agora(),
        "tentativas_consulta": lote["tentativas_consulta"] + 1,
        "resposta_consulta": resposta.corpo.decode("utf-8", errors="replace"),
    }
    if resposta.retorno is not None:
        campos.update(_aplicar_consulta(lote_id, resposta.retorno, reg))
    reg.atualizar_lote(lote_id, **campos)


def consultar_lotes_pendentes(cliente: ReinfCliente, reg: registro.Registro) -> list[int]:
    """Consulta todos os lotes do ambiente do cliente que ainda estão em processamento."""
    pendentes = [lote["id"] for lote in reg.lotes(status=registro.EM_PROCESSAMENTO, ambiente=cliente.ambiente)]
    for lote_id in pendentes:
        consultar_lote(lote_id, cliente, reg)
    return pendentes
