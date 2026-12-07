"""Validação dos XMLs contra os esquemas XSD oficiais empacotados em ``schemas/``.

O esquema é escolhido pelo namespace da raiz ``<Reinf>``; assim, um evento
gerado com namespace antigo (ex. ``v2_01_01``) é recusado aqui, antes de ir
à Receita. Ver ``schemas/README.md`` para origem e versão de cada arquivo.
"""

from __future__ import annotations

import functools
from dataclasses import dataclass
from pathlib import Path

from lxml import etree

PASTA_ESQUEMAS = Path(__file__).resolve().parent / "schemas"


class EsquemaNaoEncontradoError(LookupError):
    """Nenhum XSD empacotado declara o namespace do XML."""


@dataclass(frozen=True)
class ErroValidacao:
    linha: int
    mensagem: str

    def __str__(self) -> str:
        return f"linha {self.linha}: {self.mensagem}"


class XmlInvalidoError(ValueError):
    """XML não confere com o XSD oficial."""

    def __init__(self, namespace: str, erros: list[ErroValidacao]):
        self.namespace = namespace
        self.erros = erros
        detalhe = "; ".join(str(erro) for erro in erros[:5])
        super().__init__(f"XML inválido para {namespace}: {detalhe}")


def _parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True)


@functools.cache
def _indice_namespaces() -> dict[str, Path]:
    indice: dict[str, Path] = {}
    for arquivo in sorted(PASTA_ESQUEMAS.glob("*.xsd")):
        alvo = etree.parse(str(arquivo), _parser()).getroot().get("targetNamespace")
        if alvo and alvo != "http://www.w3.org/2000/09/xmldsig#":
            indice[alvo] = arquivo
    return indice


@functools.cache
def _esquema(namespace: str) -> etree.XMLSchema:
    arquivo = _indice_namespaces().get(namespace)
    if arquivo is None:
        raise EsquemaNaoEncontradoError(f"Sem XSD empacotado para o namespace {namespace!r}.")
    return etree.XMLSchema(etree.parse(str(arquivo), _parser()))


def namespaces_suportados() -> list[str]:
    return sorted(_indice_namespaces())


def tipo_do_namespace(namespace: str) -> str:
    """Código do evento (ex. ``R-4020``) pelo nome do XSD que declara o namespace; vazio se não for evento."""
    arquivo = _indice_namespaces().get(namespace)
    if arquivo is None or not arquivo.name.startswith("R-"):
        return ""
    return arquivo.name[:6]


def validar(xml: bytes | str | etree._Element) -> etree._Element:
    """Valida o XML contra o XSD do seu namespace; devolve a raiz ou levanta ``XmlInvalidoError``."""
    if isinstance(xml, etree._Element):
        raiz = xml
    else:
        if isinstance(xml, str):
            xml = xml.encode("utf-8")
        raiz = etree.fromstring(xml, _parser())
    namespace = etree.QName(raiz).namespace or ""
    esquema = _esquema(namespace)
    if not esquema.validate(raiz):
        erros = [ErroValidacao(erro.line, erro.message) for erro in esquema.error_log]
        raise XmlInvalidoError(namespace, erros)
    return raiz
