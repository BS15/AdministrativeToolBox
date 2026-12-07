"""Leitura das respostas da Receita (``retornoLoteEventosAssincrono/v1_00_00``).

A mesma estrutura serve ao envio (HTTP 201, com o protocolo) e à consulta do
lote (HTTP 200, com um ``retornoEvento`` por evento). Cada ``retornoEvento``
traz um evento de totalização (R-9001/R-9005/R-9011/R-9015) cujo
``infoRecEv/nrRecArqBase`` é o número do recibo do evento enviado.

A leitura ignora namespaces de propósito: a Receita versiona os namespaces
dos eventos de retorno independentemente do lote.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from lxml import etree

# cdResposta do lote (Manual do Desenvolvedor v2.8)
LOTE_EM_PROCESSAMENTO = 1
LOTE_PROCESSADO_SUCESSO = 2
LOTE_PROCESSADO_COM_OCORRENCIAS = 3
LOTE_NAO_RECEBIDO = 7
CONSULTA_COM_OCORRENCIAS = 8
LOTE_NAO_ENCONTRADO = 9
ERRO_INTERNO = 99

# cdRetorno do evento (ideRecRetorno/ideStatus)
EVENTO_SUCESSO = 0
EVENTO_ERRO = 1


class RetornoInvalidoError(ValueError):
    """Resposta da Receita que não é um XML de retorno de lote."""


@dataclass(frozen=True)
class Ocorrencia:
    codigo: str
    descricao: str
    tipo: str = ""
    localizacao: str = ""

    def como_dict(self) -> dict:
        return {"codigo": self.codigo, "descricao": self.descricao, "tipo": self.tipo, "localizacao": self.localizacao}


@dataclass(frozen=True)
class RetornoEvento:
    id_evento: str
    cd_retorno: int | None
    descricao: str
    recibo: str | None
    hash: str | None
    tipo_evento: str | None
    duplicado: bool
    ocorrencias: tuple[Ocorrencia, ...] = ()
    xml: bytes = b""

    @property
    def aceito(self) -> bool:
        return self.cd_retorno == EVENTO_SUCESSO and bool(self.recibo)


@dataclass(frozen=True)
class RetornoLote:
    cd_resposta: int
    descricao: str
    protocolo: str | None
    ocorrencias: tuple[Ocorrencia, ...] = ()
    eventos: tuple[RetornoEvento, ...] = field(default_factory=tuple)

    @property
    def em_processamento(self) -> bool:
        return self.cd_resposta == LOTE_EM_PROCESSAMENTO

    @property
    def processado(self) -> bool:
        return self.cd_resposta in (LOTE_PROCESSADO_SUCESSO, LOTE_PROCESSADO_COM_OCORRENCIAS)


def _parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True)


def _filho(elemento: etree._Element | None, nome: str) -> etree._Element | None:
    if elemento is None:
        return None
    for filho in elemento:
        if isinstance(filho.tag, str) and etree.QName(filho).localname == nome:
            return filho
    return None


def _descendente(elemento: etree._Element | None, nome: str) -> etree._Element | None:
    if elemento is None:
        return None
    for item in elemento.iter():
        if isinstance(item.tag, str) and etree.QName(item).localname == nome:
            return item
    return None


def _texto(elemento: etree._Element | None, nome: str) -> str:
    alvo = _filho(elemento, nome)
    return (alvo.text or "").strip() if alvo is not None else ""


def _inteiro(texto: str) -> int | None:
    try:
        return int(texto)
    except (TypeError, ValueError):
        return None


def _ocorrencias_lote(status: etree._Element | None) -> tuple[Ocorrencia, ...]:
    bloco = _filho(status, "ocorrencias")
    if bloco is None:
        return ()
    return tuple(
        Ocorrencia(
            codigo=_texto(item, "codigo"),
            descricao=_texto(item, "descricao"),
            tipo=_texto(item, "tipo"),
            localizacao=_texto(item, "localizacao"),
        )
        for item in bloco
        if isinstance(item.tag, str)
    )


def _retorno_evento(evento: etree._Element) -> RetornoEvento:
    conteudo = _filho(evento, "retornoEvento")
    status = _descendente(conteudo, "ideStatus")
    info = _descendente(conteudo, "infoRecEv")
    ocorrencias = tuple(
        Ocorrencia(
            codigo=_texto(reg, "codResp"),
            descricao=_texto(reg, "dscResp"),
            tipo=_texto(reg, "tpOcorr"),
            localizacao=_texto(reg, "localErroAviso"),
        )
        for reg in (status if status is not None else [])
        if isinstance(reg.tag, str) and etree.QName(reg).localname == "regOcorrs"
    )
    xml_evento = b""
    if conteudo is not None and len(conteudo):
        xml_evento = etree.tostring(conteudo[0], encoding="utf-8")
    return RetornoEvento(
        id_evento=evento.get("Id", ""),
        cd_retorno=_inteiro(_texto(status, "cdRetorno")),
        descricao=_texto(status, "descRetorno"),
        recibo=_texto(info, "nrRecArqBase") or None,
        hash=_texto(info, "hash") or None,
        tipo_evento=_texto(info, "tpEv") or None,
        duplicado=evento.get("evtDupl", "").lower() == "true",
        ocorrencias=ocorrencias,
        xml=xml_evento,
    )


def ler_retorno_lote(xml: bytes | str) -> RetornoLote:
    """Converte o XML de retorno (envio ou consulta) em ``RetornoLote``."""
    if isinstance(xml, str):
        xml = xml.encode("utf-8")
    try:
        raiz = etree.fromstring(xml, _parser())
    except etree.XMLSyntaxError as exc:
        raise RetornoInvalidoError(f"Resposta não é XML: {exc}") from exc
    corpo = _descendente(raiz, "retornoLoteEventosAssincrono")
    if corpo is None:
        raise RetornoInvalidoError("Resposta sem <retornoLoteEventosAssincrono>.")
    status = _filho(corpo, "status")
    cd_resposta = _inteiro(_texto(status, "cdResposta"))
    if cd_resposta is None:
        raise RetornoInvalidoError("Resposta sem <cdResposta>.")
    recepcao = _filho(corpo, "dadosRecepcaoLote")
    eventos_bloco = _filho(corpo, "retornoEventos")
    eventos = tuple(
        _retorno_evento(evento)
        for evento in (eventos_bloco if eventos_bloco is not None else [])
        if isinstance(evento.tag, str)
    )
    return RetornoLote(
        cd_resposta=cd_resposta,
        descricao=_texto(status, "descResposta"),
        protocolo=_texto(recepcao, "protocoloEnvio") or None,
        ocorrencias=_ocorrencias_lote(status),
        eventos=eventos,
    )
